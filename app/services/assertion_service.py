"""Assertion service integrating AssertionEngine with execution persistence and transaction boundaries."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.assertion.engine import AssertionEngine
from app.core.assertion.exceptions import DuplicateAssertionError
from app.core.assertion.types import AssertionContext, AssertionEvaluationResult
from app.core.exceptions import (
    ExecutionCaseResultNotFoundError,
    ExecutionImmutabilityViolationError,
    ExecutionRunNotFoundError,
)
from app.db.models.execution import (
    TERMINAL_EXECUTION_STATUSES,
    AssertionResult,
    ExecutionCaseResult,
    ExecutionRun,
)


class AssertionService:
    """Service orchestrating assertion evaluations and atomic persistence to the database."""

    def __init__(
        self,
        session: AsyncSession,
        engine: AssertionEngine | None = None,
    ) -> None:
        self.session = session
        self.engine = engine or AssertionEngine()

    async def get_case_result(self, case_result_id: str) -> ExecutionCaseResult:
        """Fetch an individual case result or raise ExecutionCaseResultNotFoundError."""
        stmt = select(ExecutionCaseResult).where(ExecutionCaseResult.id == case_result_id)
        result = await self.session.execute(stmt)
        cr = result.scalar_one_or_none()
        if not cr:
            raise ExecutionCaseResultNotFoundError(
                f"ExecutionCaseResult '{case_result_id}' not found.",
                details={"case_result_id": case_result_id},
            )
        return cr

    async def get_execution_run(self, run_id: str) -> ExecutionRun:
        """Fetch parent execution run or raise ExecutionRunNotFoundError."""
        stmt = select(ExecutionRun).where(ExecutionRun.id == run_id)
        result = await self.session.execute(stmt)
        run = result.scalar_one_or_none()
        if not run:
            raise ExecutionRunNotFoundError(
                f"ExecutionRun '{run_id}' not found.",
                details={"execution_id": run_id},
            )
        return run

    async def list_case_assertions(self, case_result_id: str) -> list[AssertionResult]:
        """Fetch all stored assertion results for a case result ordered by creation time."""
        await self.get_case_result(case_result_id)
        stmt = (
            select(AssertionResult)
            .where(AssertionResult.execution_case_result_id == case_result_id)
            .order_by(AssertionResult.created_at.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def evaluate_and_persist_case_assertions(
        self,
        case_result_id: str,
        specifications: list[dict[str, Any]],
        context: AssertionContext | None = None,
        allow_overwrite: bool = False,
    ) -> list[AssertionResult]:
        """Evaluate assertions against a case result's response content and atomically persist outcomes."""
        cr = await self.get_case_result(case_result_id)
        run = await self.get_execution_run(cr.execution_run_id)

        # 1. Terminal immutability enforcement
        if run.status in TERMINAL_EXECUTION_STATUSES:
            raise ExecutionImmutabilityViolationError(
                f"Cannot evaluate or persist assertions for case result '{case_result_id}': ExecutionRun '{run.id}' is in terminal state '{run.status}'.",
                details={
                    "execution_id": run.id,
                    "case_result_id": case_result_id,
                    "status": run.status,
                },
            )

        # 2. Duplicate prevention
        existing = await self.list_case_assertions(case_result_id)
        if existing and not allow_overwrite:
            raise DuplicateAssertionError(
                f"Assertion results already exist for case result '{case_result_id}' ({len(existing)} recorded).",
                details={"case_result_id": case_result_id, "existing_count": len(existing)},
            )

        # 3. Context preparation
        ctx = context or AssertionContext(
            case_id=cr.test_case_source_id,
            input_variables={},
            provider=run.provider,
            model=run.model,
        )

        # 4. Engine evaluation
        eval_results: list[AssertionEvaluationResult] = await self.engine.evaluate_suite(
            actual_output=cr.response_content or "",
            specifications=specifications,
            context=ctx,
        )

        # 5. Atomic persistence within transaction boundary
        persisted_records: list[AssertionResult] = []
        for eval_res in eval_results:
            asr = AssertionResult(
                execution_case_result_id=cr.id,
                assertion_type=eval_res.assertion_type,
                assertion_specification={
                    **eval_res.assertion_specification,
                    "name": eval_res.assertion_name or eval_res.assertion_specification.get("name"),
                    "evaluator_version": eval_res.evaluator_version,
                },
                status=eval_res.status.value,
                expected_value=eval_res.expected_value,
                actual_value=eval_res.actual_value,
                failure_message=eval_res.failure_message,
                execution_duration_ms=eval_res.execution_duration_ms,
            )
            self.session.add(asr)
            persisted_records.append(asr)

        await self.session.commit()
        for asr in persisted_records:
            await self.session.refresh(asr)

        return persisted_records
