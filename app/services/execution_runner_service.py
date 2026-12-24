"""Execution Runner Service for orchestrating end-to-end prompt test execution.

Integrates:
- Phase 1: Immutable Prompt Registry and Jinja2 rendering.
- Phase 2: Frozen SuiteSnapshot test cases.
- Phase 3.1: Execution persistence (ExecutionRun, ExecutionCaseResult, ProviderAttempt, AssertionResult).
- Phase 3.2: Vendor-independent provider abstraction, mock provider, retries, and pricing.
- Phase 3.3: Deterministic AssertionEngine and AssertionService.
"""

import asyncio
import math
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.assertion.engine import AssertionEngine
from app.core.assertion.types import AssertionContext
from app.core.exceptions import (
    BudgetExceededError,
    ExecutionImmutabilityViolationError,
    ExecutionVerificationError,
    InvalidStateTransitionError,
    PromptNotExecutableError,
    SnapshotNotExecutableError,
)
from app.core.provider.base import LLMProviderAdapter
from app.core.provider.exceptions import ProviderError
from app.core.provider.http_client import (
    AttemptTelemetry,
    ResilientHttpClient,
    RetryConfig,
    TimeoutConfig,
)
from app.core.provider.pricing import calculate_cost_usd
from app.core.provider.types import (
    ProviderMessage,
    ProviderRequest,
    ProviderResponse,
)
from app.db.models.dataset import SuiteSnapshot
from app.db.models.execution import (
    TERMINAL_EXECUTION_STATUSES,
    ExecutionCaseResult,
    ExecutionEvent,
    ExecutionRun,
)
from app.db.models.prompt import PromptVersion
from app.schemas.execution import (
    CostRecordRequest,
    ExecutionCaseResultCreate,
    ExecutionCaseResultUpdate,
    ExecutionRunTransitionRequest,
)
from app.services.assertion_service import AssertionService
from app.services.dataset_fingerprint_service import compute_dataset_fingerprint
from app.services.execution_service import ExecutionService
from app.services.fingerprint_service import compute_prompt_fingerprint
from app.services.provider_service import (
    ProviderAdapterFactory,
    ProviderService,
    default_provider_factory,
)
from app.services.template_engine import render_messages


class ExecutionRunnerService:
    """Orchestrates end-to-end test execution runs against frozen snapshots and prompt versions."""

    def __init__(
        self,
        session: AsyncSession,
        execution_service: ExecutionService | None = None,
        provider_service: ProviderService | None = None,
        assertion_service: AssertionService | None = None,
        provider_factory: ProviderAdapterFactory | None = None,
        assertion_engine: AssertionEngine | None = None,
    ) -> None:
        self.session = session
        self.provider_factory = provider_factory or default_provider_factory
        self.assertion_engine = assertion_engine or AssertionEngine()
        self.execution_service = execution_service or ExecutionService(session)
        self.provider_service = provider_service or ProviderService(
            session, factory=self.provider_factory
        )
        self.assertion_service = assertion_service or AssertionService(
            session, engine=self.assertion_engine
        )
        self._session_lock = asyncio.Lock()

    # -------------------------------------------------------------------------
    # Main Execution Orchestrator
    # -------------------------------------------------------------------------

    async def execute_run(
        self,
        run_id: str,
        cancellation_token: asyncio.Event | None = None,
    ) -> ExecutionRun:
        """Execute an entire test suite snapshot against an immutable prompt version end-to-end."""
        # 1. Retrieve execution run
        run = await self.execution_service.get_execution_run(run_id)

        # 2. Check initial status
        if run.status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"ExecutionRun '{run_id}' is in terminal state '{run.status}' and cannot be executed.",
                details={"execution_id": run_id, "status": run.status},
            )
        if run.status != "QUEUED":
            raise InvalidStateTransitionError(
                f"ExecutionRun '{run_id}' cannot start execution: expected status 'QUEUED', got '{run.status}'.",
                details={"execution_id": run_id, "current_status": run.status},
            )

        cancel_event = cancellation_token or asyncio.Event()

        # Check early cancellation
        if cancel_event.is_set():
            return await self.execution_service.transition_execution_status(
                run.id,
                ExecutionRunTransitionRequest(
                    target_status="CANCELLED",
                    failure_code="USER_CANCELLED",
                    failure_summary="Execution cancelled prior to runner dispatch.",
                ),
            )

        # 3. Transition to RUNNING as worker initiates task dispatch
        run = await self.execution_service.transition_execution_status(
            run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
        )

        # 4. Preflight Identity & Provenance Verification
        pv_stmt = (
            select(PromptVersion)
            .where(PromptVersion.id == run.prompt_version_id)
            .options(selectinload(PromptVersion.family))
        )
        pv_res = await self.session.execute(pv_stmt)
        prompt_version = pv_res.scalar_one_or_none()
        if not prompt_version or prompt_version.status != "PUBLISHED":
            current_st = prompt_version.status if prompt_version else "NOT_FOUND"
            await self._mark_run_failed(
                run.id,
                failure_code="PROMPT_NOT_PUBLISHED",
                failure_summary=f"Prompt version '{run.prompt_version_id}' is not in PUBLISHED state ({current_st}).",
            )
            raise PromptNotExecutableError(
                f"Cannot execute against prompt version '{run.prompt_version_id}': status is '{current_st}'.",
                details={"prompt_version_id": run.prompt_version_id, "status": current_st},
            )

        # Verify prompt fingerprint
        is_prompt_v2 = prompt_version.prompt_fingerprint.startswith("PROMPT_V2:")
        prompt_algo = "V2" if is_prompt_v2 else "V1"
        recomputed_prompt_fp = compute_prompt_fingerprint(
            prompt_version.messages_template,
            prompt_version.variable_definitions,
            version=prompt_algo,
        )
        if recomputed_prompt_fp != run.prompt_fingerprint:
            await self._mark_run_failed(
                run.id,
                failure_code="VERIFICATION_FAILED",
                failure_summary="Prompt fingerprint verification failed between run and stored prompt version.",
            )
            raise ExecutionVerificationError(
                f"Prompt fingerprint verification failed for run '{run.id}'.",
                details={
                    "run_prompt_fingerprint": run.prompt_fingerprint,
                    "recomputed_prompt_fingerprint": recomputed_prompt_fp,
                },
            )

        # Verify suite snapshot
        snp_stmt = select(SuiteSnapshot).where(SuiteSnapshot.id == run.snapshot_id)
        snp_res = await self.session.execute(snp_stmt)
        snapshot = snp_res.scalar_one_or_none()
        if not snapshot or snapshot.case_count <= 0:
            count = snapshot.case_count if snapshot else 0
            await self._mark_run_failed(
                run.id,
                failure_code="EMPTY_SNAPSHOT",
                failure_summary=f"Suite snapshot '{run.snapshot_id}' contains {count} cases.",
            )
            raise SnapshotNotExecutableError(
                f"Suite snapshot '{run.snapshot_id}' contains {count} cases and cannot be executed.",
                details={"snapshot_id": run.snapshot_id, "case_count": count},
            )

        # Verify snapshot fingerprint
        is_snap_v2 = snapshot.snapshot_fingerprint.startswith("DATASET_V2:")
        snap_algo = "V2" if is_snap_v2 else "V1"
        cases = snapshot.snapshot_content.get("cases", [])
        suite_name = snapshot.snapshot_content.get("suite_name", "")
        recomputed_snap_fp = compute_dataset_fingerprint(
            suite_name=suite_name,
            ordered_cases=cases,
            dataset_version=snapshot.snapshot_version,
            version=snap_algo,
        )
        if recomputed_snap_fp != run.dataset_fingerprint:
            await self._mark_run_failed(
                run.id,
                failure_code="VERIFICATION_FAILED",
                failure_summary="Suite snapshot fingerprint verification failed against stored snapshot.",
            )
            raise ExecutionVerificationError(
                f"Suite snapshot fingerprint verification failed for run '{run.id}'.",
                details={
                    "run_dataset_fingerprint": run.dataset_fingerprint,
                    "recomputed_snapshot_fingerprint": recomputed_snap_fp,
                },
            )

        # 5. Extract Concurrency & Configuration
        exec_cfg = run.execution_config or {}
        max_concurrency = int(exec_cfg.get("max_concurrency", 5))
        max_concurrency = max(1, min(50, max_concurrency))
        semaphore = asyncio.Semaphore(max_concurrency)

        per_request_timeout = float(exec_cfg.get("per_request_timeout_seconds", 30.0))
        per_request_timeout = max(1.0, min(300.0, per_request_timeout))

        max_retries = int(exec_cfg.get("max_retries", 3))
        max_retries = max(0, min(5, max_retries))
        allow_ambiguous = bool(exec_cfg.get("allow_ambiguous_retries", False))

        retry_base_delay = float(exec_cfg.get("retry_base_delay_seconds", 0.05))
        retry_base_delay = max(0.01, min(10.0, retry_base_delay))
        retry_max_delay = float(exec_cfg.get("retry_max_delay_seconds", 2.0))
        retry_jitter = bool(exec_cfg.get("retry_jitter", True))

        retry_config = RetryConfig(
            max_retries=max_retries,
            base_delay_seconds=retry_base_delay,
            max_delay_seconds=retry_max_delay,
            jitter=retry_jitter,
            respect_retry_after=True,
            allow_ambiguous_retries=allow_ambiguous,
        )
        http_client = ResilientHttpClient(
            retry_config=retry_config,
            timeout_config=TimeoutConfig(overall_timeout_seconds=per_request_timeout),
        )

        # Resolve provider adapter
        adapter: LLMProviderAdapter = self.provider_factory.get_adapter(run.provider, exec_cfg)

        # Shared tracking state
        accumulated_cost = Decimal("0.000000")
        accumulated_input_tokens = 0
        accumulated_output_tokens = 0
        budget_cap_hit = False

        # 6. Execute Test Cases
        async def _execute_single_case(
            case_data: dict[str, Any], case_order: int
        ) -> ExecutionCaseResult:
            nonlocal \
                accumulated_cost, \
                accumulated_input_tokens, \
                accumulated_output_tokens, \
                budget_cap_hit

            case_source_id = case_data.get("case_id", f"case_{case_order}")

            # Check cooperative cancellation
            if cancel_event.is_set():
                is_budget = budget_cap_hit or (
                    run.max_budget_usd is not None and accumulated_cost >= run.max_budget_usd
                )
                fail_code = "BUDGET_EXCEEDED" if is_budget else "CANCELLED"
                fail_summary = (
                    f"Execution cancelled: financial budget limit of ${run.max_budget_usd} USD reached."
                    if is_budget
                    else "Execution run was cancelled prior to task initiation."
                )
                async with self._session_lock:
                    cr = await self.execution_service.create_case_result(
                        run.id,
                        ExecutionCaseResultCreate(
                            test_case_source_id=case_source_id,
                            case_order=case_order,
                            rendered_prompt=[],
                            status="CANCELLED",
                        ),
                    )
                    return await self.execution_service.update_case_result(
                        cr.id,
                        ExecutionCaseResultUpdate(
                            status="CANCELLED",
                            failure_code=fail_code,
                            failure_summary=fail_summary,
                        ),
                    )

            # Check financial budget cap
            if run.max_budget_usd is not None and accumulated_cost >= run.max_budget_usd:
                budget_cap_hit = True
                cancel_event.set()
                async with self._session_lock:
                    cr = await self.execution_service.create_case_result(
                        run.id,
                        ExecutionCaseResultCreate(
                            test_case_source_id=case_source_id,
                            case_order=case_order,
                            rendered_prompt=[],
                            status="CANCELLED",
                        ),
                    )
                    return await self.execution_service.update_case_result(
                        cr.id,
                        ExecutionCaseResultUpdate(
                            status="CANCELLED",
                            failure_code="BUDGET_EXCEEDED",
                            failure_summary=f"Execution cancelled: financial budget limit of ${run.max_budget_usd} USD reached.",
                        ),
                    )

            async with semaphore:
                # Re-check cancellation token after semaphore acquisition
                if cancel_event.is_set():
                    is_budget = budget_cap_hit or (
                        run.max_budget_usd is not None and accumulated_cost >= run.max_budget_usd
                    )
                    fail_code = "BUDGET_EXCEEDED" if is_budget else "CANCELLED"
                    fail_summary = (
                        f"Execution cancelled: financial budget limit of ${run.max_budget_usd} USD reached."
                        if is_budget
                        else "Execution run was cancelled."
                    )
                    async with self._session_lock:
                        cr = await self.execution_service.create_case_result(
                            run.id,
                            ExecutionCaseResultCreate(
                                test_case_source_id=case_source_id,
                                case_order=case_order,
                                rendered_prompt=[],
                                status="CANCELLED",
                            ),
                        )
                        return await self.execution_service.update_case_result(
                            cr.id,
                            ExecutionCaseResultUpdate(
                                status="CANCELLED",
                                failure_code=fail_code,
                                failure_summary=fail_summary,
                            ),
                        )

                # Step A: Prompt Rendering
                rendered_prompt_json: list[dict[str, str]] = []
                render_error: Exception | None = None
                rendered_messages = None

                try:
                    rendered_messages = render_messages(
                        messages=prompt_version.messages_template,
                        variable_definitions=prompt_version.variable_definitions,
                        provided_values=case_data.get("input_variables") or {},
                    )
                    rendered_prompt_json = [
                        {
                            "role": m.role.value if hasattr(m.role, "value") else str(m.role),
                            "content": m.content,
                        }
                        for m in rendered_messages
                    ]
                except Exception as ex:
                    render_error = ex

                # Step B: Create initial ExecutionCaseResult
                async with self._session_lock:
                    case_res = await self.execution_service.create_case_result(
                        run.id,
                        ExecutionCaseResultCreate(
                            test_case_source_id=case_source_id,
                            case_order=case_order,
                            rendered_prompt=rendered_prompt_json,
                            status="RUNNING",
                        ),
                    )

                # If render failed, isolate to this case and return
                if render_error is not None:
                    async with self._session_lock:
                        return await self.execution_service.update_case_result(
                            case_res.id,
                            ExecutionCaseResultUpdate(
                                status="FAILED",
                                failure_code="RENDER_ERROR",
                                failure_summary=str(render_error),
                            ),
                        )

                # Step C: Construct Provider Request
                provider_messages = [
                    ProviderMessage(
                        role=m.role.value if hasattr(m.role, "value") else str(m.role),
                        content=m.content,
                    )
                    for m in rendered_messages
                ]
                req_id = f"req-{run.id[:8]}-{case_res.id[:8]}"
                provider_req = ProviderRequest(
                    request_id=req_id,
                    model=run.model,
                    messages=provider_messages,
                    temperature=float(exec_cfg.get("temperature", 0.0)),
                    top_p=float(exec_cfg.get("top_p", 1.0)),
                    max_tokens=int(exec_cfg.get("max_tokens", 1024)),
                    seed=exec_cfg.get("seed"),
                    stop_sequences=exec_cfg.get("stop_sequences", []),
                    timeout_seconds=per_request_timeout,
                )
                req_fingerprint = provider_req.compute_fingerprint()

                # Step C.1: Atomic Budget Reservation Estimation
                est_cost = Decimal("0.000000")
                if run.max_budget_usd is not None:
                    if run.provider.lower() == "mock":
                        sim_c = exec_cfg.get("simulated_cost_per_case")
                        if sim_c is not None:
                            est_cost = Decimal(str(sim_c))
                    else:
                        est_inp = max(10, len(str(rendered_prompt_json)) // 3)
                        est_out = int(exec_cfg.get("max_tokens", 1024))
                        est_cost = calculate_cost_usd(run.provider, run.model, est_inp, est_out)

                has_reservation = False
                reserved_amount = Decimal("0.000000")

                if run.max_budget_usd is not None and est_cost > Decimal("0.000000"):
                    try:
                        async with self._session_lock:
                            await self.execution_service.reserve_budget(run.id, est_cost)
                        has_reservation = True
                        reserved_amount = est_cost
                    except BudgetExceededError:
                        budget_cap_hit = True
                        cancel_event.set()
                        async with self._session_lock:
                            return await self.execution_service.update_case_result(
                                case_res.id,
                                ExecutionCaseResultUpdate(
                                    status="CANCELLED",
                                    failure_code="BUDGET_EXCEEDED",
                                    failure_summary=f"Budget reservation of ${est_cost} USD exceeded remaining budget limit of ${run.max_budget_usd} USD.",
                                    estimated_cost_usd=est_cost,
                                ),
                            )

                # Step D: Resilient Provider Invocation with Attempt Telemetry Recording
                async def _on_attempt_completed(telemetry: AttemptTelemetry) -> None:
                    async with self._session_lock:
                        await self.provider_service.record_attempt_telemetry(
                            case_result_id=case_res.id,
                            telemetry=telemetry,
                            provider=run.provider,
                            model=run.model,
                            request_fingerprint=req_fingerprint,
                        )

                response: ProviderResponse | None = None
                provider_exception: Exception | None = None

                async def _invoke_adapter_call(_httpx_client: Any) -> ProviderResponse:
                    return await adapter.generate(provider_req)

                try:
                    try:
                        res, _ = await http_client.execute_request_with_retries(
                            provider=run.provider,
                            model=run.model,
                            request_func=_invoke_adapter_call,
                            on_attempt_completed=_on_attempt_completed,
                        )
                        response = res
                    except Exception as p_ex:
                        provider_exception = p_ex

                    # If provider call threw an unrecoverable error
                    if provider_exception is not None or response is None:
                        err_code = "PROVIDER_ERROR"
                        err_msg = str(provider_exception)
                        if isinstance(provider_exception, ProviderError):
                            err_code = provider_exception.category.value
                            err_msg = provider_exception.message

                        if has_reservation:
                            async with self._session_lock:
                                await self.execution_service.record_cost(
                                    run.id,
                                    CostRecordRequest(
                                        actual_cost_usd=Decimal("0.000000"),
                                        released_reservation_usd=reserved_amount,
                                        input_tokens=0,
                                        output_tokens=0,
                                    ),
                                )
                            has_reservation = False

                        async with self._session_lock:
                            return await self.execution_service.update_case_result(
                                case_res.id,
                                ExecutionCaseResultUpdate(
                                    status="FAILED",
                                    failure_code=err_code,
                                    failure_summary=err_msg,
                                    estimated_cost_usd=est_cost,
                                ),
                            )

                    # Step E: Accounting & Token Recording
                    inp_tok = response.usage.input_tokens
                    out_tok = response.usage.output_tokens
                    case_latency = response.latency_ms
                    case_cost = calculate_cost_usd(run.provider, run.model, inp_tok, out_tok)

                    accumulated_cost += case_cost
                    accumulated_input_tokens += inp_tok
                    accumulated_output_tokens += out_tok

                    async with self._session_lock:
                        await self.execution_service.record_cost(
                            run.id,
                            CostRecordRequest(
                                actual_cost_usd=case_cost,
                                released_reservation_usd=reserved_amount,
                                input_tokens=inp_tok,
                                output_tokens=out_tok,
                            ),
                        )
                    has_reservation = False

                    # Check budget breach immediately after case cost accounting
                    if run.max_budget_usd is not None and accumulated_cost >= run.max_budget_usd:
                        budget_cap_hit = True
                        cancel_event.set()

                    # Step F: Update Case Result with completion output before assertions
                    async with self._session_lock:
                        case_res = await self.execution_service.update_case_result(
                            case_res.id,
                            ExecutionCaseResultUpdate(
                                status="RUNNING",
                                response_content=response.text_content,
                                input_tokens=inp_tok,
                                output_tokens=out_tok,
                                latency_ms=case_latency,
                                estimated_cost_usd=est_cost,
                                actual_cost_usd=case_cost,
                            ),
                        )
                finally:
                    if has_reservation:
                        try:
                            async with self._session_lock:
                                await self.execution_service.record_cost(
                                    run.id,
                                    CostRecordRequest(
                                        actual_cost_usd=Decimal("0.000000"),
                                        released_reservation_usd=reserved_amount,
                                        input_tokens=0,
                                        output_tokens=0,
                                    ),
                                )
                        except Exception:
                            pass

                # Step G: Assertion Evaluation & Persistence
                specs = self._resolve_case_assertions(case_data, run.assertion_config or {})
                final_status = "SUCCESS"
                failure_code: str | None = None
                failure_summary: str | None = None

                if specs:
                    ctx = AssertionContext(
                        case_id=case_source_id,
                        input_variables=case_data.get("input_variables") or {},
                        provider=run.provider,
                        model=run.model,
                    )
                    async with self._session_lock:
                        persisted_assertions = (
                            await self.assertion_service.evaluate_and_persist_case_assertions(
                                case_res.id, specs, context=ctx
                            )
                        )

                    failed_assertions = [
                        a for a in persisted_assertions if a.status in ("FAILED", "ERROR")
                    ]
                    if failed_assertions:
                        final_status = "FAILED"
                        failure_code = "ASSERTION_FAILED"
                        failure_summary = "; ".join(
                            f"[{a.assertion_specification.get('name') or a.assertion_type}] {a.failure_message or 'Assertion failed'}"
                            for a in failed_assertions
                        )[:500]

                # Step H: Final Case Status Update
                async with self._session_lock:
                    return await self.execution_service.update_case_result(
                        case_res.id,
                        ExecutionCaseResultUpdate(
                            status=final_status,
                            response_content=response.text_content,
                            input_tokens=inp_tok,
                            output_tokens=out_tok,
                            latency_ms=case_latency,
                            estimated_cost_usd=est_cost,
                            actual_cost_usd=case_cost,
                            failure_code=failure_code,
                            failure_summary=failure_summary,
                        ),
                    )

        # Schedule all cases respecting concurrency
        case_tasks = [
            _execute_single_case(case_data=c, case_order=idx) for idx, c in enumerate(cases)
        ]

        try:
            results: list[ExecutionCaseResult] = await asyncio.gather(*case_tasks)
        except Exception as batch_ex:
            await self._mark_run_failed(
                run.id,
                failure_code="RUNNER_EXCEPTION",
                failure_summary=f"Unhandled exception during batch execution: {batch_ex}",
            )
            raise

        # 7. Final Rollup & Terminal Transition
        passed_count = sum(
            1 for r in results if r.status in ("SUCCESS", "PASSED") and not r.failure_code
        )
        failed_count = sum(
            1
            for r in results
            if r.status == "FAILED"
            or (r.failure_code and r.failure_code not in ("CANCELLED", "BUDGET_EXCEEDED"))
        )
        cancelled_count = sum(
            1
            for r in results
            if r.status == "CANCELLED" or r.failure_code in ("CANCELLED", "BUDGET_EXCEEDED")
        )

        target_status = "COMPLETED"
        run_failure_code: str | None = None
        run_failure_summary: str | None = None

        if budget_cap_hit or any(r.failure_code == "BUDGET_EXCEEDED" for r in results):
            target_status = "COMPLETED_WITH_FAILURES"
            run_failure_code = "BUDGET_EXCEEDED"
            run_failure_summary = (
                f"Financial budget cap exceeded: accumulated spend reached "
                f"${accumulated_cost:.6f} USD (limit: ${run.max_budget_usd:.6f} USD)."
            )
        elif cancel_event.is_set() or cancelled_count > 0:
            target_status = "CANCELLED"
            run_failure_code = "USER_CANCELLED"
            run_failure_summary = (
                f"Execution cancelled: {cancelled_count} case(s) cancelled, {passed_count} passed."
            )
        elif failed_count > 0:
            target_status = "COMPLETED_WITH_FAILURES"
            run_failure_code = "CASES_FAILED"
            run_failure_summary = (
                f"{failed_count} of {len(results)} test cases failed assertions or provider errors."
            )
        else:
            target_status = "COMPLETED"

        # Reconcile any remaining budget reservation before terminal transition
        if run.reserved_budget_usd > Decimal("0.000000"):
            run = await self.execution_service.record_cost(
                run.id,
                CostRecordRequest(
                    actual_cost_usd=Decimal("0.000000"),
                    released_reservation_usd=run.reserved_budget_usd,
                    input_tokens=0,
                    output_tokens=0,
                ),
            )

        run = await self.execution_service.transition_execution_status(
            run.id,
            ExecutionRunTransitionRequest(
                target_status=target_status,
                failure_code=run_failure_code,
                failure_summary=run_failure_summary,
            ),
        )

        # 8. Record Completion Event
        evt = ExecutionEvent(
            execution_run_id=run.id,
            event_type="RUN_COMPLETED",
            event_data={
                "status": target_status,
                "total_cases": len(results),
                "passed_cases": passed_count,
                "failed_cases": failed_count,
                "cancelled_cases": cancelled_count,
                "total_input_tokens": run.total_input_tokens,
                "total_output_tokens": run.total_output_tokens,
                "actual_cost_usd": str(run.actual_cost_usd),
                "failure_code": run_failure_code,
            },
        )
        self.session.add(evt)
        await self.session.commit()
        await self.session.refresh(run)

        return run

    # -------------------------------------------------------------------------
    # Helper & Assertion Resolution Methods
    # -------------------------------------------------------------------------

    run_execution = execute_run  # Public alias

    def _resolve_case_assertions(
        self,
        case_data: dict[str, Any],
        assertion_config: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Normalize and merge assertions from test case outcomes, case overrides, and suite defaults."""
        case_id = case_data.get("case_id", "")
        expected_outcomes = case_data.get("expected_outcomes") or {}

        specs: list[dict[str, Any]] = []

        # 1. Case-specific assertions in snapshot expected_outcomes
        if isinstance(expected_outcomes, dict) and "assertions" in expected_outcomes:
            case_assts = expected_outcomes.get("assertions")
            if isinstance(case_assts, list):
                specs.extend(case_assts)
        elif isinstance(expected_outcomes, list):
            specs.extend(expected_outcomes)

        # 2. Case overrides from run assertion_config
        case_overrides = assertion_config.get("case_overrides", {})
        if isinstance(case_overrides, dict) and case_id in case_overrides:
            override_list = case_overrides[case_id]
            if isinstance(override_list, list):
                specs.extend(override_list)

        # 3. Default assertions from run assertion_config
        default_assts = assertion_config.get("default_assertions") or assertion_config.get(
            "assertions"
        )
        if isinstance(default_assts, list):
            specs.extend(default_assts)

        # 4. Normalize specifications
        normalized: list[dict[str, Any]] = []
        seen_names: set[str] = set()

        for idx, s in enumerate(specs):
            if not isinstance(s, dict):
                continue
            item = dict(s)

            # Support evaluator_type or assertion_type
            asst_type = (
                item.pop("assertion_type", None)
                or item.pop("evaluator_type", None)
                or "exact_match"
            )
            item["assertion_type"] = asst_type

            # Support assertion_name or name
            name = (
                item.pop("name", None) or item.pop("assertion_name", None) or f"{asst_type}_{idx}"
            )
            item["name"] = name

            # Unpack nested config if present and remove 'config' key
            config = item.pop("config", None)
            if isinstance(config, dict):
                for k, v in config.items():
                    item.setdefault(k, v)

            if name not in seen_names:
                seen_names.add(name)
                normalized.append(item)

        return normalized

    async def _mark_run_failed(
        self,
        run_id: str,
        failure_code: str,
        failure_summary: str,
    ) -> None:
        """Helper to mark run as FAILED with diagnostics."""
        try:
            await self.execution_service.transition_execution_status(
                run_id,
                ExecutionRunTransitionRequest(
                    target_status="FAILED",
                    failure_code=failure_code,
                    failure_summary=failure_summary,
                ),
            )
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # Execution Analytical Summary
    # -------------------------------------------------------------------------

    async def get_execution_summary(self, run_id: str) -> dict[str, Any]:
        """Compute comprehensive analytical summary for an execution run."""
        run = await self.execution_service.get_execution_run(run_id)
        case_results = await self.execution_service.list_case_results(run_id, limit=1000)

        # Total duration
        duration_sec = 0.0
        if run.started_at and run.completed_at:
            duration_sec = round((run.completed_at - run.started_at).total_seconds(), 2)

        # Case metrics
        total_cases = len(case_results)
        passed_cases = sum(
            1 for c in case_results if c.status in ("SUCCESS", "PASSED") and not c.failure_code
        )
        failed_cases = sum(
            1
            for c in case_results
            if c.status == "FAILED"
            or (c.failure_code and c.failure_code not in ("CANCELLED", "BUDGET_EXCEEDED"))
        )
        errored_cases = sum(
            1 for c in case_results if c.status == "ERROR" or c.failure_code == "PROVIDER_ERROR"
        )
        cancelled_cases = sum(
            1
            for c in case_results
            if c.status == "CANCELLED" or c.failure_code in ("CANCELLED", "BUDGET_EXCEEDED")
        )
        pass_rate = round((passed_cases / total_cases) * 100.0, 2) if total_cases > 0 else 0.0

        # Latency percentiles
        latencies = sorted(c.latency_ms for c in case_results if c.latency_ms > 0)
        if latencies:
            min_ms = latencies[0]
            max_ms = latencies[-1]
            mean_ms = round(sum(latencies) / len(latencies), 1)

            def _percentile(data: list[int], pct: float) -> int:
                k = (len(data) - 1) * pct
                f = math.floor(k)
                c = math.ceil(k)
                if f == c:
                    return data[int(k)]
                d0 = data[int(f)] * (c - k)
                d1 = data[int(c)] * (k - f)
                return int(round(d0 + d1))

            p50_ms = _percentile(latencies, 0.50)
            p90_ms = _percentile(latencies, 0.90)
            p95_ms = _percentile(latencies, 0.95)
            p99_ms = _percentile(latencies, 0.99)
        else:
            min_ms = max_ms = mean_ms = p50_ms = p90_ms = p95_ms = p99_ms = 0

        # Assertion metrics across cases
        total_assts = 0
        passed_assts = 0
        failed_assts = 0
        errored_assts = 0
        breakdown_by_evaluator: dict[str, int] = {}

        for cr in case_results:
            case_assts = await self.assertion_service.list_case_assertions(cr.id)
            total_assts += len(case_assts)
            for a in case_assts:
                if a.status == "PASSED":
                    passed_assts += 1
                elif a.status == "FAILED":
                    failed_assts += 1
                    breakdown_by_evaluator[a.assertion_type] = (
                        breakdown_by_evaluator.get(a.assertion_type, 0) + 1
                    )
                elif a.status == "ERROR":
                    errored_assts += 1
                    breakdown_by_evaluator[a.assertion_type] = (
                        breakdown_by_evaluator.get(a.assertion_type, 0) + 1
                    )

        # Provider attempt metrics
        total_attempts = 0
        initial_attempts = 0
        retried_attempts = 0
        rate_limits = 0
        ambiguous_timeouts = 0

        for cr in case_results:
            attempts = await self.execution_service.list_provider_attempts(cr.id)
            total_attempts += len(attempts)
            for att in attempts:
                if att.attempt_number == 1:
                    initial_attempts += 1
                else:
                    retried_attempts += 1
                if att.status == "FAILED" and att.error_category == "RATE_LIMITED":
                    rate_limits += 1
                if att.ambiguous_outcome or att.error_category == "AMBIGUOUS_TIMEOUT":
                    ambiguous_timeouts += 1

        sum_est_cost = sum((cr.estimated_cost_usd or Decimal("0.000000")) for cr in case_results)
        is_simulated = run.provider.lower().strip() == "mock"
        pricing_snap = (
            run.execution_config.get("pricing_snapshot")
            if isinstance(run.execution_config, dict)
            else None
        )

        return {
            "execution_id": run.id,
            "status": run.status,
            "duration_seconds": duration_sec,
            "case_metrics": {
                "total_cases": total_cases,
                "passed": passed_cases,
                "failed": failed_cases,
                "errored": errored_cases,
                "cancelled": cancelled_cases,
                "pass_rate_pct": pass_rate,
            },
            "token_metrics": {
                "total_input_tokens": run.total_input_tokens,
                "total_output_tokens": run.total_output_tokens,
                "total_tokens": run.total_tokens,
                "estimated_cost_usd": float(run.actual_cost_usd),
                "actual_cost_usd": float(run.actual_cost_usd),
            },
            "latency_metrics": {
                "min_ms": min_ms,
                "p50_ms": p50_ms,
                "p90_ms": p90_ms,
                "p95_ms": p95_ms,
                "p99_ms": p99_ms,
                "max_ms": max_ms,
                "mean_ms": mean_ms,
            },
            "assertion_metrics": {
                "total_assertions_evaluated": total_assts,
                "passed": passed_assts,
                "failed": failed_assts,
                "errored": errored_assts,
                "failure_breakdown_by_evaluator": breakdown_by_evaluator,
            },
            "provider_attempt_metrics": {
                "total_attempts": total_attempts,
                "initial_attempts": initial_attempts,
                "retried_attempts": retried_attempts,
                "rate_limits_encountered": rate_limits,
                "ambiguous_timeouts_encountered": ambiguous_timeouts,
            },
            "estimated_cost_usd": sum_est_cost
            if sum_est_cost > Decimal("0")
            else run.actual_cost_usd,
            "actual_cost_usd": run.actual_cost_usd,
            "reserved_budget_usd": run.reserved_budget_usd,
            "is_simulated_cost": is_simulated,
            "pricing_snapshot": pricing_snap,
        }
