"""Execution Service managing Execution Runs, Case Results, Provider Attempts, Assertions, and Events."""

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import case, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    BudgetExceededError,
    ExecutionCaseResultNotFoundError,
    ExecutionImmutabilityViolationError,
    ExecutionRunNotFoundError,
    ExecutionVerificationError,
    InvalidStateTransitionError,
    PromptCompatibilityError,
    PromptNotExecutableError,
    PromptVersionNotFoundError,
    SnapshotNotExecutableError,
    SuiteSnapshotNotFoundError,
)
from app.core.provider.pricing import get_pricing_snapshot
from app.db.models.dataset import SuiteSnapshot
from app.db.models.execution import (
    TERMINAL_EXECUTION_STATUSES,
    AssertionResult,
    ExecutionCaseResult,
    ExecutionEvent,
    ExecutionRun,
    ProviderAttempt,
)
from app.db.models.prompt import PromptVersion
from app.schemas.execution import (
    AssertionResultCreate,
    CostRecordRequest,
    ExecutionCaseResultCreate,
    ExecutionCaseResultUpdate,
    ExecutionEventCreate,
    ExecutionRunCreate,
    ExecutionRunTransitionRequest,
    ProviderAttemptCreate,
)
from app.services.dataset_fingerprint_service import compute_dataset_fingerprint
from app.services.fingerprint_service import compute_prompt_fingerprint
from app.services.secret_scanner import validate_no_secrets_in_fields


def compute_execution_fingerprint(
    prompt_fingerprint: str,
    dataset_fingerprint: str,
    provider: str,
    model: str,
    execution_config: dict[str, Any],
    assertion_config: dict[str, Any],
) -> str:
    """Calculate deterministic SHA-256 composite fingerprint for an execution identity."""
    payload = {
        "assertion_config": assertion_config,
        "dataset_fingerprint": dataset_fingerprint,
        "execution_config": execution_config,
        "model": model.strip(),
        "prompt_fingerprint": prompt_fingerprint,
        "provider": provider.strip().lower(),
    }
    canonical_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
    return f"EXEC_V1:{digest}"


def compute_payload_hash(
    prompt_version_id: str,
    snapshot_id: str,
    provider: str,
    model: str,
    execution_config: dict[str, Any],
    assertion_config: dict[str, Any],
    max_budget_usd: Decimal | None,
) -> str:
    """Compute deterministic SHA-256 hash of execution creation request payload."""
    filtered_cfg = {
        k: v
        for k, v in execution_config.items()
        if not k.startswith("_") and k not in ("idempotency_key", "auto_start")
    }
    payload = {
        "assertion_config": assertion_config,
        "execution_config": filtered_cfg,
        "max_budget_usd": str(max_budget_usd) if max_budget_usd is not None else None,
        "model": model.strip(),
        "prompt_version_id": prompt_version_id,
        "provider": provider.strip().lower(),
        "snapshot_id": snapshot_id,
    }
    canonical_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


VALID_STATE_TRANSITIONS: dict[str, set[str]] = {
    "QUEUED": {"RUNNING", "CANCELLED"},
    "RUNNING": {"COMPLETED", "COMPLETED_WITH_FAILURES", "FAILED", "CANCELLED"},
    "COMPLETED": set(),
    "COMPLETED_WITH_FAILURES": set(),
    "FAILED": set(),
    "CANCELLED": set(),
}


class ExecutionService:
    """Database repository and domain service for execution runs and persistence entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # -------------------------------------------------------------------------
    # Execution Run Lifecycle
    # -------------------------------------------------------------------------

    async def create_execution_run(self, req: ExecutionRunCreate) -> ExecutionRun:
        """Verify prompt and snapshot identity, then create a new ExecutionRun in QUEUED state."""
        # 1. Verify PromptVersion
        pv_stmt = (
            select(PromptVersion)
            .where(PromptVersion.id == req.prompt_version_id)
            .options(selectinload(PromptVersion.family))
        )
        pv_res = await self.session.execute(pv_stmt)
        prompt_version = pv_res.scalar_one_or_none()
        if not prompt_version:
            raise PromptVersionNotFoundError(
                f"Prompt version '{req.prompt_version_id}' was not found.",
                details={"prompt_version_id": req.prompt_version_id},
            )

        # Enforce PUBLISHED status
        if prompt_version.status != "PUBLISHED":
            raise PromptNotExecutableError(
                f"Cannot execute against prompt version '{prompt_version.id}': status is '{prompt_version.status}'. Only 'PUBLISHED' prompt versions can be executed.",
                details={
                    "prompt_version_id": prompt_version.id,
                    "current_status": prompt_version.status,
                },
            )

        # Recompute and verify prompt fingerprint (V2 if prefix is PROMPT_V2, else V1)
        is_prompt_v2 = prompt_version.prompt_fingerprint.startswith("PROMPT_V2:")
        prompt_algo_version = "V2" if is_prompt_v2 else "V1"
        recomputed_prompt_fp = compute_prompt_fingerprint(
            prompt_version.messages_template,
            prompt_version.variable_definitions,
            version=prompt_algo_version,
        )
        if recomputed_prompt_fp != prompt_version.prompt_fingerprint:
            raise ExecutionVerificationError(
                f"Prompt version '{prompt_version.id}' fingerprint verification failed: stored '{prompt_version.prompt_fingerprint}' does not match recomputed '{recomputed_prompt_fp}'.",
                details={
                    "prompt_version_id": prompt_version.id,
                    "stored_fingerprint": prompt_version.prompt_fingerprint,
                    "recomputed_fingerprint": recomputed_prompt_fp,
                },
            )

        # 2. Verify SuiteSnapshot
        snp_stmt = select(SuiteSnapshot).where(SuiteSnapshot.id == req.snapshot_id)
        snp_res = await self.session.execute(snp_stmt)
        snapshot = snp_res.scalar_one_or_none()
        if not snapshot:
            raise SuiteSnapshotNotFoundError(
                f"Suite snapshot '{req.snapshot_id}' was not found.",
                details={"snapshot_id": req.snapshot_id},
            )

        if snapshot.case_count <= 0:
            raise SnapshotNotExecutableError(
                f"Suite snapshot '{snapshot.id}' contains 0 test cases and cannot be executed.",
                details={"snapshot_id": snapshot.id, "case_count": snapshot.case_count},
            )

        # Recompute and verify snapshot fingerprint (V2 if prefix is DATASET_V2, else V1)
        is_v2 = snapshot.snapshot_fingerprint.startswith("DATASET_V2:")
        algo_version = "V2" if is_v2 else "V1"
        cases = snapshot.snapshot_content.get("cases", [])
        suite_name = snapshot.snapshot_content.get("suite_name", "")
        recomputed_snap_fp = compute_dataset_fingerprint(
            suite_name=suite_name,
            ordered_cases=cases,
            dataset_version=snapshot.snapshot_version,
            version=algo_version,
        )
        if recomputed_snap_fp != snapshot.snapshot_fingerprint:
            raise ExecutionVerificationError(
                f"Suite snapshot '{snapshot.id}' fingerprint verification failed: stored '{snapshot.snapshot_fingerprint}' does not match recomputed '{recomputed_snap_fp}'.",
                details={
                    "snapshot_id": snapshot.id,
                    "stored_fingerprint": snapshot.snapshot_fingerprint,
                    "recomputed_fingerprint": recomputed_snap_fp,
                },
            )

        # 3. Check variable contract: every snapshot case must satisfy required prompt variables
        required_var_names = {
            vd.get("name") if isinstance(vd, dict) else vd.name
            for vd in prompt_version.variable_definitions
            if (vd.get("required", True) if isinstance(vd, dict) else getattr(vd, "required", True))
        }

        for idx, case_data in enumerate(cases):
            input_vars = case_data.get("input_variables") or {}
            missing = required_var_names - set(input_vars.keys())
            if missing:
                case_name = case_data.get("name", f"CaseIndex_{idx}")
                raise PromptCompatibilityError(
                    f"Test case '{case_name}' at index {idx} fails variable contract: missing required variables {sorted(missing)}.",
                    details={
                        "case_name": case_name,
                        "case_index": idx,
                        "missing_variables": sorted(missing),
                        "prompt_version_id": prompt_version.id,
                    },
                )

        # 4. Check Provider & Model specifications
        if not req.provider or not req.provider.strip():
            raise ExecutionVerificationError("Provider identifier cannot be empty.")
        if not req.model or not req.model.strip():
            raise ExecutionVerificationError("Model identifier cannot be empty.")

        # 5. Compute composite execution fingerprint
        exec_fp = compute_execution_fingerprint(
            prompt_fingerprint=prompt_version.prompt_fingerprint,
            dataset_fingerprint=snapshot.snapshot_fingerprint,
            provider=req.provider,
            model=req.model,
            execution_config=req.execution_config,
            assertion_config=req.assertion_config,
        )

        # 6. Check parent execution if provided
        if req.parent_execution_id:
            parent = await self.get_execution_run(req.parent_execution_id)
            if not parent:
                raise ExecutionRunNotFoundError(
                    f"Parent execution run '{req.parent_execution_id}' was not found.",
                    details={"parent_execution_id": req.parent_execution_id},
                )

        # 7. Compute deterministic payload hash for idempotency verification
        payload_hash = compute_payload_hash(
            prompt_version_id=prompt_version.id,
            snapshot_id=snapshot.id,
            provider=req.provider,
            model=req.model,
            execution_config=req.execution_config,
            assertion_config=req.assertion_config,
            max_budget_usd=req.max_budget_usd,
        )

        persisted_cfg = dict(req.execution_config)
        persisted_cfg["_idempotency_payload_hash"] = payload_hash
        pricing_snap = get_pricing_snapshot(req.provider, req.model)
        persisted_cfg["pricing_snapshot"] = pricing_snap
        persisted_cfg["is_simulated_cost"] = req.provider.lower().strip() == "mock"
        if req.idempotency_key:
            persisted_cfg["idempotency_key"] = req.idempotency_key.strip()

        # 8. Persist ExecutionRun entity
        idemp_val = req.idempotency_key.strip() if req.idempotency_key else None
        run = ExecutionRun(
            idempotency_key=idemp_val,
            parent_execution_id=req.parent_execution_id,
            prompt_family_id=prompt_version.prompt_family_id,
            prompt_version_id=prompt_version.id,
            prompt_fingerprint=prompt_version.prompt_fingerprint,
            prompt_fingerprint_version="PROMPT_V2" if is_prompt_v2 else "PROMPT_V1",
            suite_id=snapshot.suite_id,
            snapshot_id=snapshot.id,
            dataset_fingerprint=snapshot.snapshot_fingerprint,
            dataset_fingerprint_version="DATASET_V2" if is_v2 else "DATASET_V1",
            execution_fingerprint=exec_fp,
            provider=req.provider.strip(),
            model=req.model.strip(),
            execution_config=persisted_cfg,
            assertion_config=req.assertion_config,
            status="QUEUED",
            max_budget_usd=req.max_budget_usd,
            reserved_budget_usd=Decimal("0.000000"),
            actual_cost_usd=Decimal("0.000000"),
        )
        self.session.add(run)
        await self.session.flush()

        # 9. Record initial RUN_QUEUED audit event
        event = ExecutionEvent(
            execution_run_id=run.id,
            event_type="RUN_QUEUED",
            event_data={
                "provider": run.provider,
                "model": run.model,
                "execution_fingerprint": run.execution_fingerprint,
                "case_count": snapshot.case_count,
            },
        )
        self.session.add(event)
        await self.session.commit()
        await self.session.refresh(run)
        return run

    async def get_execution_run(self, run_id: str) -> ExecutionRun:
        """Retrieve an ExecutionRun by ID or raise ExecutionRunNotFoundError."""
        stmt = select(ExecutionRun).where(ExecutionRun.id == run_id)
        result = await self.session.execute(stmt)
        run = result.scalar_one_or_none()
        if not run:
            raise ExecutionRunNotFoundError(
                f"ExecutionRun '{run_id}' was not found.",
                details={"execution_id": run_id},
            )
        return run

    async def get_execution_run_by_idempotency_key(
        self, idempotency_key: str
    ) -> ExecutionRun | None:
        """Retrieve an ExecutionRun by client-supplied idempotency key if present."""
        if not idempotency_key or not idempotency_key.strip():
            return None
        clean_key = idempotency_key.strip()
        stmt = (
            select(ExecutionRun)
            .where(
                or_(
                    ExecutionRun.idempotency_key == clean_key,
                    ExecutionRun.execution_config["idempotency_key"].as_string() == clean_key,
                )
            )
            .order_by(ExecutionRun.created_at.desc())
        )
        res = await self.session.execute(stmt)
        return res.scalars().first()

    def validate_idempotency_payload(
        self, existing: ExecutionRun, new_req: ExecutionRunCreate
    ) -> bool:
        """Verify whether incoming execution request payload matches an existing run."""
        new_hash = compute_payload_hash(
            prompt_version_id=new_req.prompt_version_id,
            snapshot_id=new_req.snapshot_id,
            provider=new_req.provider,
            model=new_req.model,
            execution_config=new_req.execution_config,
            assertion_config=new_req.assertion_config,
            max_budget_usd=new_req.max_budget_usd,
        )

        existing_cfg = existing.execution_config or {}
        stored_hash = existing_cfg.get("_idempotency_payload_hash")
        if stored_hash:
            return str(stored_hash) == str(new_hash)

        existing_hash = compute_payload_hash(
            prompt_version_id=existing.prompt_version_id,
            snapshot_id=existing.snapshot_id,
            provider=existing.provider,
            model=existing.model,
            execution_config=existing_cfg,
            assertion_config=existing.assertion_config or {},
            max_budget_usd=existing.max_budget_usd,
        )
        return str(existing_hash) == str(new_hash)

    async def cancel_execution(self, execution_id: str) -> ExecutionRun:
        """Cooperatively request cancellation of an execution run and update timestamps."""
        run = await self.get_execution_run(execution_id)
        if run.status in TERMINAL_EXECUTION_STATUSES:
            return run

        now = datetime.now(UTC)
        if run.status == "QUEUED":
            return await self.transition_execution_status(
                run.id,
                ExecutionRunTransitionRequest(
                    target_status="CANCELLED",
                    failure_code="USER_CANCELLED",
                    failure_summary="Execution cancelled by user request while queued.",
                ),
            )

        # For RUNNING execution, record cancellation requested timestamp
        run.cancellation_requested_at = now
        await self.session.commit()
        await self.session.refresh(run)
        return run

    async def list_execution_runs(
        self,
        prompt_version_id: str | None = None,
        snapshot_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ExecutionRun]:
        """List execution runs with optional filtering by prompt version, snapshot, and status."""
        stmt = select(ExecutionRun).order_by(ExecutionRun.created_at.desc())
        if prompt_version_id:
            stmt = stmt.where(ExecutionRun.prompt_version_id == prompt_version_id)
        if snapshot_id:
            stmt = stmt.where(ExecutionRun.snapshot_id == snapshot_id)
        if status:
            stmt = stmt.where(ExecutionRun.status == status.upper())
        stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def transition_execution_status(
        self,
        run_id: str,
        req: ExecutionRunTransitionRequest,
    ) -> ExecutionRun:
        """Atomically transition an execution run to a target status with validation."""
        run = await self.get_execution_run(run_id)
        current_status = run.status
        target_status = req.target_status.upper()

        if current_status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"ExecutionRun '{run_id}' is in terminal state '{current_status}' and cannot transition to '{target_status}'.",
                details={
                    "execution_id": run_id,
                    "current_status": current_status,
                    "target_status": target_status,
                },
            )

        valid_targets = VALID_STATE_TRANSITIONS.get(current_status, set())
        if target_status not in valid_targets:
            raise InvalidStateTransitionError(
                f"Illegal state transition from '{current_status}' to '{target_status}' for ExecutionRun '{run_id}'.",
                details={
                    "execution_id": run_id,
                    "current_status": current_status,
                    "target_status": target_status,
                    "valid_transitions": sorted(valid_targets),
                },
            )

        now = datetime.now(UTC)
        values_to_update: dict[str, Any] = {"status": target_status}

        if target_status == "RUNNING" and not run.started_at:
            values_to_update["started_at"] = now
        elif target_status in TERMINAL_EXECUTION_STATUSES:
            values_to_update["completed_at"] = now
            if target_status == "CANCELLED" and not run.cancellation_requested_at:
                values_to_update["cancellation_requested_at"] = now
            if req.failure_code:
                values_to_update["failure_code"] = req.failure_code
            if req.failure_summary:
                values_to_update["failure_summary"] = req.failure_summary

        # Atomic conditional update
        stmt = (
            update(ExecutionRun)
            .where(ExecutionRun.id == run_id, ExecutionRun.status == current_status)
            .values(**values_to_update)
        )
        res = await self.session.execute(stmt)
        if res.rowcount == 0:
            raise InvalidStateTransitionError(
                f"Concurrent state transition collision on ExecutionRun '{run_id}'. Current state changed concurrently.",
                details={
                    "execution_id": run_id,
                    "attempted_transition": f"{current_status} -> {target_status}",
                },
            )

        # Record transition event
        event = ExecutionEvent(
            execution_run_id=run.id,
            event_type=f"STATE_{target_status}",
            event_data={
                "from_status": current_status,
                "to_status": target_status,
                "failure_code": req.failure_code,
                "timestamp_utc": now.isoformat(),
            },
        )
        self.session.add(event)
        await self.session.commit()
        await self.session.refresh(run)
        return run

    # -------------------------------------------------------------------------
    # Budget Accounting Operations
    # -------------------------------------------------------------------------

    async def reserve_budget(self, run_id: str, amount_usd: Decimal) -> ExecutionRun:
        """Atomically reserve financial budget for an execution run."""
        if amount_usd <= Decimal("0"):
            raise ValueError("Budget reservation amount must be strictly positive.")
        run = await self.get_execution_run(run_id)
        if run.status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"Cannot reserve budget for ExecutionRun '{run_id}': run is in terminal state '{run.status}'.",
                details={"execution_id": run_id, "status": run.status},
            )

        if run.max_budget_usd is not None:
            # Atomic conditional update enforcing budget cap
            stmt = (
                update(ExecutionRun)
                .where(
                    ExecutionRun.id == run_id,
                    ExecutionRun.reserved_budget_usd + amount_usd <= ExecutionRun.max_budget_usd,
                )
                .values(reserved_budget_usd=ExecutionRun.reserved_budget_usd + amount_usd)
            )
            result = await self.session.execute(stmt)
            if result.rowcount == 0:
                await self.session.refresh(run)
                remaining = (
                    (run.max_budget_usd - run.reserved_budget_usd)
                    if run.max_budget_usd
                    else Decimal("0")
                )
                raise BudgetExceededError(
                    f"Budget reservation of ${amount_usd} exceeds remaining budget of ${remaining} (max: ${run.max_budget_usd}, reserved: ${run.reserved_budget_usd}).",
                    details={
                        "execution_id": run_id,
                        "requested_amount_usd": str(amount_usd),
                        "reserved_budget_usd": str(run.reserved_budget_usd),
                        "max_budget_usd": str(run.max_budget_usd),
                        "remaining_budget_usd": str(remaining),
                    },
                )
        else:
            # Uncapped budget: atomic increment
            stmt = (
                update(ExecutionRun)
                .where(ExecutionRun.id == run_id)
                .values(reserved_budget_usd=ExecutionRun.reserved_budget_usd + amount_usd)
            )
            await self.session.execute(stmt)

        await self.session.commit()
        await self.session.refresh(run)
        return run

    async def record_cost(self, run_id: str, req: CostRecordRequest) -> ExecutionRun:
        """Atomically record actual financial cost and release budget reservation."""
        run = await self.get_execution_run(run_id)

        stmt = (
            update(ExecutionRun)
            .where(ExecutionRun.id == run_id)
            .values(
                actual_cost_usd=ExecutionRun.actual_cost_usd + req.actual_cost_usd,
                reserved_budget_usd=case(
                    (
                        ExecutionRun.reserved_budget_usd >= req.released_reservation_usd,
                        ExecutionRun.reserved_budget_usd - req.released_reservation_usd,
                    ),
                    else_=Decimal("0.000000"),
                ),
                total_input_tokens=ExecutionRun.total_input_tokens + req.input_tokens,
                total_output_tokens=ExecutionRun.total_output_tokens + req.output_tokens,
            )
        )
        await self.session.execute(stmt)
        await self.session.commit()
        await self.session.refresh(run)
        return run

    # -------------------------------------------------------------------------
    # Case Results, Provider Attempts & Assertions
    # -------------------------------------------------------------------------

    async def create_case_result(
        self,
        run_id: str,
        req: ExecutionCaseResultCreate,
    ) -> ExecutionCaseResult:
        """Create an initial test case result record for an execution run."""
        run = await self.get_execution_run(run_id)
        if run.status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"Cannot add case result to ExecutionRun '{run_id}': run is in terminal state '{run.status}'.",
                details={"execution_id": run_id, "status": run.status},
            )

        case_res = ExecutionCaseResult(
            execution_run_id=run.id,
            test_case_source_id=req.test_case_source_id,
            case_order=req.case_order,
            rendered_prompt=req.rendered_prompt,
            status=req.status.upper(),
        )
        self.session.add(case_res)
        await self.session.commit()
        await self.session.refresh(case_res)
        return case_res

    async def get_case_result(self, case_result_id: str) -> ExecutionCaseResult:
        """Retrieve an ExecutionCaseResult by ID."""
        stmt = select(ExecutionCaseResult).where(ExecutionCaseResult.id == case_result_id)
        result = await self.session.execute(stmt)
        cr = result.scalar_one_or_none()
        if not cr:
            raise ExecutionCaseResultNotFoundError(
                f"ExecutionCaseResult '{case_result_id}' was not found.",
                details={"case_result_id": case_result_id},
            )
        return cr

    async def list_case_results(
        self,
        run_id: str,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ExecutionCaseResult]:
        """List case results for an execution run ordered by case_order."""
        await self.get_execution_run(run_id)
        stmt = (
            select(ExecutionCaseResult)
            .where(ExecutionCaseResult.execution_run_id == run_id)
            .order_by(ExecutionCaseResult.case_order.asc())
        )
        if status:
            stmt = stmt.where(ExecutionCaseResult.status == status.upper())
        stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_case_result(
        self,
        case_result_id: str,
        req: ExecutionCaseResultUpdate,
    ) -> ExecutionCaseResult:
        """Record completion, tokens, cost, and output for a case result."""
        cr = await self.get_case_result(case_result_id)
        run = await self.get_execution_run(cr.execution_run_id)
        if run.status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"Cannot update case result '{case_result_id}': ExecutionRun '{run.id}' is in terminal state '{run.status}'.",
                details={"execution_id": run.id, "case_result_id": case_result_id},
            )

        cr.status = req.status.upper()
        cr.response_content = req.response_content
        cr.input_tokens = req.input_tokens
        cr.output_tokens = req.output_tokens
        cr.latency_ms = req.latency_ms
        cr.estimated_cost_usd = req.estimated_cost_usd
        cr.actual_cost_usd = req.actual_cost_usd
        cr.failure_code = req.failure_code
        cr.failure_summary = req.failure_summary
        cr.completed_at = datetime.now(UTC)

        await self.session.commit()
        await self.session.refresh(cr)
        return cr

    async def create_provider_attempt(
        self,
        case_result_id: str,
        req: ProviderAttemptCreate,
    ) -> ProviderAttempt:
        """Record an independent provider network attempt."""
        cr = await self.get_case_result(case_result_id)
        run = await self.get_execution_run(cr.execution_run_id)
        if run.status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"Cannot add provider attempt to case result '{case_result_id}': ExecutionRun '{run.id}' is in terminal state '{run.status}'.",
                details={"execution_id": run.id, "case_result_id": case_result_id},
            )

        att = ProviderAttempt(
            execution_case_result_id=cr.id,
            attempt_number=req.attempt_number,
            provider=req.provider,
            model=req.model,
            request_fingerprint=req.request_fingerprint,
            provider_request_id=req.provider_request_id,
            status=req.status.upper(),
            error_category=req.error_category,
            retryable=req.retryable,
            ambiguous_outcome=req.ambiguous_outcome,
            input_tokens=req.input_tokens,
            output_tokens=req.output_tokens,
            latency_ms=req.latency_ms,
            estimated_cost_usd=req.estimated_cost_usd,
            actual_cost_usd=req.actual_cost_usd,
            completed_at=datetime.now(UTC),
        )
        self.session.add(att)
        await self.session.commit()
        await self.session.refresh(att)
        return att

    async def list_provider_attempts(self, case_result_id: str) -> list[ProviderAttempt]:
        """List all attempts for a given case result ordered by attempt_number."""
        await self.get_case_result(case_result_id)
        stmt = (
            select(ProviderAttempt)
            .where(ProviderAttempt.execution_case_result_id == case_result_id)
            .order_by(ProviderAttempt.attempt_number.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create_assertion_result(
        self,
        case_result_id: str,
        req: AssertionResultCreate,
    ) -> AssertionResult:
        """Record an evaluated assertion outcome."""
        cr = await self.get_case_result(case_result_id)
        run = await self.get_execution_run(cr.execution_run_id)
        if run.status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"Cannot add assertion result to case result '{case_result_id}': ExecutionRun '{run.id}' is in terminal state '{run.status}'.",
                details={"execution_id": run.id, "case_result_id": case_result_id},
            )

        asr = AssertionResult(
            execution_case_result_id=cr.id,
            assertion_type=req.assertion_type,
            assertion_specification=req.assertion_specification,
            status=req.status.upper(),
            expected_value=req.expected_value,
            actual_value=req.actual_value,
            failure_message=req.failure_message,
            execution_duration_ms=req.execution_duration_ms,
        )
        self.session.add(asr)
        await self.session.commit()
        await self.session.refresh(asr)
        return asr

    async def list_assertion_results(self, case_result_id: str) -> list[AssertionResult]:
        """List all assertion outcomes for a case result."""
        await self.get_case_result(case_result_id)
        stmt = (
            select(AssertionResult)
            .where(AssertionResult.execution_case_result_id == case_result_id)
            .order_by(AssertionResult.created_at.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    # -------------------------------------------------------------------------
    # Execution Audit Events
    # -------------------------------------------------------------------------

    async def create_execution_event(
        self,
        run_id: str,
        req: ExecutionEventCreate,
    ) -> ExecutionEvent:
        """Record an append-only audit event for an execution run."""
        await self.get_execution_run(run_id)
        validate_no_secrets_in_fields("ExecutionEvent", {"event_data": req.event_data})

        evt = ExecutionEvent(
            execution_run_id=run_id,
            execution_case_result_id=req.execution_case_result_id,
            event_type=req.event_type,
            event_data=req.event_data,
        )
        self.session.add(evt)
        await self.session.commit()
        await self.session.refresh(evt)
        return evt

    async def list_execution_events(self, run_id: str) -> list[ExecutionEvent]:
        """List all audit events for an execution run."""
        await self.get_execution_run(run_id)
        stmt = (
            select(ExecutionEvent)
            .where(ExecutionEvent.execution_run_id == run_id)
            .order_by(ExecutionEvent.created_at.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
