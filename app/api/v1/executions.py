"""FastAPI versioned router for Execution persistence, lifecycle, and background orchestration."""

import asyncio
import os
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import (
    get_execution_runner_service,
    get_execution_service,
    get_session_factory,
    get_task_manager,
)
from app.core.exceptions import (
    ExecutionCaseResultNotFoundError,
    IdempotencyPayloadConflictError,
)
from app.schemas.execution import (
    AssertionResultCreate,
    AssertionResultResponse,
    BudgetReservationRequest,
    CostRecordRequest,
    ExecutionCancelResponse,
    ExecutionCaseResultCreate,
    ExecutionCaseResultResponse,
    ExecutionCaseResultUpdate,
    ExecutionEventCreate,
    ExecutionEventResponse,
    ExecutionRunCreate,
    ExecutionRunResponse,
    ExecutionRunTransitionRequest,
    ExecutionSummaryResponse,
    ProviderAttemptCreate,
    ProviderAttemptResponse,
)
from app.services.execution_runner_service import ExecutionRunnerService
from app.services.execution_service import ExecutionService
from app.services.task_manager import ExecutionTaskManager

router = APIRouter(prefix="/executions", tags=["executions"])

_idempotency_locks: dict[str, asyncio.Lock] = {}
_idemp_meta_lock = asyncio.Lock()


async def _get_idempotency_lock(key: str) -> asyncio.Lock:
    async with _idemp_meta_lock:
        if key not in _idempotency_locks:
            _idempotency_locks[key] = asyncio.Lock()
        return _idempotency_locks[key]


@router.post(
    "",
    response_model=ExecutionRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and schedule a new execution run record",
)
async def create_execution(
    payload: ExecutionRunCreate,
    idempotency_key_header: str | None = Header(None, alias="Idempotency-Key"),
    service: ExecutionService = Depends(get_execution_service),
    task_manager: ExecutionTaskManager = Depends(get_task_manager),
    session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> Any:
    """Create an immutable ExecutionRun binding a published PromptVersion and frozen SuiteSnapshot.

    Supports optional idempotency deduplication:
    - If idempotency_key is provided (via body or 'Idempotency-Key' header) and matches an existing run:
      - Returns existing record with HTTP 200 OK if payload matches.
      - Returns HTTP 409 Conflict if payload parameters differ.
    - If auto_start is True (or defaulted for mock/configured providers), schedules asynchronous background execution.
    """
    idemp_key = (payload.idempotency_key or idempotency_key_header or "").strip() or None

    async def _handle_create() -> Any:
        # Idempotency deduplication check
        if idemp_key:
            existing = await service.get_execution_run_by_idempotency_key(idemp_key)
            if existing:
                if service.validate_idempotency_payload(existing, payload):
                    # Return existing execution run with HTTP 200 OK (deduplicated)
                    resp_dto = ExecutionRunResponse.model_validate(existing)
                    return Response(
                        content=resp_dto.model_dump_json(),
                        media_type="application/json",
                        status_code=status.HTTP_200_OK,
                    )
                else:
                    raise IdempotencyPayloadConflictError(
                        f"Idempotency key '{idemp_key}' was previously used with a different execution payload.",
                        details={
                            "idempotency_key": idemp_key,
                            "existing_execution_id": existing.id,
                        },
                    )

        # Attach resolved idempotency key
        if idemp_key:
            payload.idempotency_key = idemp_key

        # Create parent ExecutionRun record with atomic conflict resolution
        try:
            run = await service.create_execution_run(payload)
        except IntegrityError as err:
            # Concurrent request claimed the same idempotency key at the database level
            await service.session.rollback()
            if idemp_key:
                existing = await service.get_execution_run_by_idempotency_key(idemp_key)
                if existing:
                    if service.validate_idempotency_payload(existing, payload):
                        resp_dto = ExecutionRunResponse.model_validate(existing)
                        return Response(
                            content=resp_dto.model_dump_json(),
                            media_type="application/json",
                            status_code=status.HTTP_200_OK,
                        )
                    else:
                        raise IdempotencyPayloadConflictError(
                            f"Idempotency key '{idemp_key}' was previously used with a different execution payload.",
                            details={
                                "idempotency_key": idemp_key,
                                "existing_execution_id": existing.id,
                            },
                        ) from err
            raise

        # In-process asynchronous task dispatch
        should_dispatch = payload.auto_start
        if should_dispatch is None:
            if payload.provider.lower() == "mock":
                should_dispatch = True
            elif payload.provider.lower() == "openai" and bool(
                os.environ.get("OPENAI_API_KEY", "").strip()
            ):
                should_dispatch = True
            else:
                should_dispatch = False

        if should_dispatch:
            task_manager.dispatch_execution(run.id, session_factory=session_factory)

        return ExecutionRunResponse.model_validate(run)

    if idemp_key:
        lock = await _get_idempotency_lock(idemp_key)
        async with lock:
            return await _handle_create()
    return await _handle_create()


@router.get(
    "",
    response_model=list[ExecutionRunResponse],
    summary="List execution runs with optional filters",
)
async def list_executions(
    prompt_version_id: str | None = Query(None, description="Filter by prompt version ID"),
    snapshot_id: str | None = Query(None, description="Filter by suite snapshot ID"),
    status_filter: str | None = Query(
        None, alias="status", description="Filter by status (QUEUED, RUNNING, COMPLETED, etc.)"
    ),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    service: ExecutionService = Depends(get_execution_service),
) -> list[ExecutionRunResponse]:
    """List execution runs matching query parameters."""
    runs = await service.list_execution_runs(
        prompt_version_id=prompt_version_id,
        snapshot_id=snapshot_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return [ExecutionRunResponse.model_validate(r) for r in runs]


@router.get(
    "/{execution_id}",
    response_model=ExecutionRunResponse,
    summary="Retrieve an execution run by ID",
)
async def get_execution(
    execution_id: str,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionRunResponse:
    """Retrieve detailed metadata and state of an execution run."""
    run = await service.get_execution_run(execution_id)
    return ExecutionRunResponse.model_validate(run)


@router.get(
    "/{execution_id}/summary",
    response_model=ExecutionSummaryResponse,
    summary="Retrieve analytical execution summary, token consumption, and latency percentiles",
)
async def get_execution_summary(
    execution_id: str,
    runner_service: ExecutionRunnerService = Depends(get_execution_runner_service),
) -> ExecutionSummaryResponse:
    """Retrieve aggregated analytical summary of an execution run."""
    summary = await runner_service.get_execution_summary(execution_id)
    return ExecutionSummaryResponse.model_validate(summary)


@router.post(
    "/{execution_id}/cancel",
    response_model=ExecutionCancelResponse,
    summary="Request cooperative cancellation of a queued or running execution",
)
async def cancel_execution(
    execution_id: str,
    service: ExecutionService = Depends(get_execution_service),
    task_manager: ExecutionTaskManager = Depends(get_task_manager),
) -> ExecutionCancelResponse:
    """Signal cooperative cancellation to an in-flight or queued execution run."""
    task_manager.request_cancellation(execution_id)
    run = await service.cancel_execution(execution_id)

    cases = await service.list_case_results(execution_id, limit=200)
    completed_cases = sum(1 for c in cases if c.status in ("PASSED", "SUCCESS", "FAILED", "ERROR"))
    cancelled_cases = sum(1 for c in cases if c.status == "CANCELLED")

    message = (
        "Execution run cancelled immediately while queued."
        if run.status == "CANCELLED"
        else "Execution cancellation initiated. In-flight requests will terminate gracefully."
    )

    return ExecutionCancelResponse(
        id=run.id,
        status=run.status,
        message=message,
        cases_completed_before_cancellation=completed_cases,
        cases_cancelled=cancelled_cases,
    )


@router.post(
    "/{execution_id}/transitions",
    response_model=ExecutionRunResponse,
    summary="Perform a validated lifecycle state transition",
)
async def transition_execution(
    execution_id: str,
    payload: ExecutionRunTransitionRequest,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionRunResponse:
    """Transition an execution run to a target status with atomic validation."""
    run = await service.transition_execution_status(execution_id, payload)
    return ExecutionRunResponse.model_validate(run)


@router.post(
    "/{execution_id}/budget/reserve",
    response_model=ExecutionRunResponse,
    summary="Atomically reserve financial budget",
)
async def reserve_budget(
    execution_id: str,
    payload: BudgetReservationRequest,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionRunResponse:
    """Reserve budget for an execution run, rejecting if exceeding max_budget_usd."""
    run = await service.reserve_budget(execution_id, payload.amount_usd)
    return ExecutionRunResponse.model_validate(run)


@router.post(
    "/{execution_id}/budget/record-cost",
    response_model=ExecutionRunResponse,
    summary="Record actual cost and release reservation",
)
async def record_cost(
    execution_id: str,
    payload: CostRecordRequest,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionRunResponse:
    """Record actual cost incurred and release corresponding budget reservation."""
    run = await service.record_cost(execution_id, payload)
    return ExecutionRunResponse.model_validate(run)


# -----------------------------------------------------------------------------
# Case Results
# -----------------------------------------------------------------------------


@router.get(
    "/{execution_id}/cases",
    response_model=list[ExecutionCaseResultResponse],
    summary="List case results for an execution run",
)
async def list_case_results(
    execution_id: str,
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    service: ExecutionService = Depends(get_execution_service),
) -> list[ExecutionCaseResultResponse]:
    """List case results ordered by case_order."""
    cases = await service.list_case_results(
        execution_id, status=status_filter, limit=limit, offset=offset
    )
    return [ExecutionCaseResultResponse.model_validate(c) for c in cases]


@router.post(
    "/{execution_id}/cases",
    response_model=ExecutionCaseResultResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an initial case result record",
)
async def create_case_result(
    execution_id: str,
    payload: ExecutionCaseResultCreate,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionCaseResultResponse:
    """Create a case result record for an execution run."""
    cr = await service.create_case_result(execution_id, payload)
    return ExecutionCaseResultResponse.model_validate(cr)


@router.patch(
    "/cases/{case_result_id}",
    response_model=ExecutionCaseResultResponse,
    summary="Record execution outcome for a case result",
)
async def update_case_result(
    case_result_id: str,
    payload: ExecutionCaseResultUpdate,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionCaseResultResponse:
    """Update case result with final status, tokens, latency, cost, and output."""
    cr = await service.update_case_result(case_result_id, payload)
    return ExecutionCaseResultResponse.model_validate(cr)


# -----------------------------------------------------------------------------
# Provider Attempts
# -----------------------------------------------------------------------------


@router.get(
    "/cases/{case_result_id}/attempts",
    response_model=list[ProviderAttemptResponse],
    summary="List provider attempts for a case result",
)
@router.get(
    "/{execution_id}/cases/{case_result_id}/attempts",
    response_model=list[ProviderAttemptResponse],
    summary="List provider attempts for a case result under an execution",
)
async def list_provider_attempts(
    case_result_id: str,
    execution_id: str | None = None,
    service: ExecutionService = Depends(get_execution_service),
) -> list[ProviderAttemptResponse]:
    """Retrieve independent audit attempts for a case result with execution boundary isolation."""
    cr = await service.get_case_result(case_result_id)
    if execution_id:
        await service.get_execution_run(execution_id)
        if cr.execution_run_id != execution_id:
            raise ExecutionCaseResultNotFoundError(
                f"Case result '{case_result_id}' does not belong to execution '{execution_id}'.",
                details={"execution_id": execution_id, "case_result_id": case_result_id},
            )
    attempts = await service.list_provider_attempts(case_result_id)
    return [ProviderAttemptResponse.model_validate(a) for a in attempts]


@router.post(
    "/cases/{case_result_id}/attempts",
    response_model=ProviderAttemptResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a provider attempt",
)
async def create_provider_attempt(
    case_result_id: str,
    payload: ProviderAttemptCreate,
    service: ExecutionService = Depends(get_execution_service),
) -> ProviderAttemptResponse:
    """Record an individual network attempt to an LLM provider."""
    await service.get_case_result(case_result_id)
    att = await service.create_provider_attempt(case_result_id, payload)
    return ProviderAttemptResponse.model_validate(att)


# -----------------------------------------------------------------------------
# Assertion Results
# -----------------------------------------------------------------------------


@router.get(
    "/cases/{case_result_id}/assertions",
    response_model=list[AssertionResultResponse],
    summary="List assertion outcomes for a case result",
)
@router.get(
    "/{execution_id}/cases/{case_result_id}/assertions",
    response_model=list[AssertionResultResponse],
    summary="List assertion outcomes for a case result under an execution",
)
async def list_assertion_results(
    case_result_id: str,
    execution_id: str | None = None,
    service: ExecutionService = Depends(get_execution_service),
) -> list[AssertionResultResponse]:
    """List all evaluated assertion outcomes for a case result with execution boundary isolation."""
    cr = await service.get_case_result(case_result_id)
    if execution_id:
        await service.get_execution_run(execution_id)
        if cr.execution_run_id != execution_id:
            raise ExecutionCaseResultNotFoundError(
                f"Case result '{case_result_id}' does not belong to execution '{execution_id}'.",
                details={"execution_id": execution_id, "case_result_id": case_result_id},
            )
    assertions = await service.list_assertion_results(case_result_id)
    return [AssertionResultResponse.model_validate(a) for a in assertions]


@router.post(
    "/cases/{case_result_id}/assertions",
    response_model=AssertionResultResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record an assertion outcome",
)
async def create_assertion_result(
    case_result_id: str,
    payload: AssertionResultCreate,
    service: ExecutionService = Depends(get_execution_service),
) -> AssertionResultResponse:
    """Record an evaluated assertion outcome for a case result."""
    await service.get_case_result(case_result_id)
    asr = await service.create_assertion_result(case_result_id, payload)
    return AssertionResultResponse.model_validate(asr)


# -----------------------------------------------------------------------------
# Execution Events
# -----------------------------------------------------------------------------


@router.get(
    "/{execution_id}/events",
    response_model=list[ExecutionEventResponse],
    summary="List audit events for an execution run",
)
async def list_execution_events(
    execution_id: str,
    service: ExecutionService = Depends(get_execution_service),
) -> list[ExecutionEventResponse]:
    """List append-only audit events for an execution run."""
    events = await service.list_execution_events(execution_id)
    return [ExecutionEventResponse.model_validate(e) for e in events]


@router.post(
    "/{execution_id}/events",
    response_model=ExecutionEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record an execution event",
)
async def create_execution_event(
    execution_id: str,
    payload: ExecutionEventCreate,
    service: ExecutionService = Depends(get_execution_service),
) -> ExecutionEventResponse:
    """Record an audit event for an execution run."""
    evt = await service.create_execution_event(execution_id, payload)
    return ExecutionEventResponse.model_validate(evt)
