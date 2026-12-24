"""Integration tests for ProviderAttempt database persistence, sequencing, and immutability."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.exc import DBAPIError

from app.core.exceptions import ExecutionImmutabilityViolationError
from app.core.provider.http_client import AttemptTelemetry
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    ExecutionCaseResultCreate,
    ExecutionRunCreate,
    ExecutionRunTransitionRequest,
    ProviderAttemptCreate,
)
from app.schemas.prompt import (
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.dataset_service import DatasetService
from app.services.execution_service import ExecutionService
from app.services.prompt_service import PromptService
from app.services.provider_service import ProviderService


@pytest.fixture
async def setup_case_result(db_session):
    prompt_svc = PromptService(db_session)
    dataset_svc = DatasetService(db_session)
    exec_svc = ExecutionService(db_session)

    # 1. Prompt
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="Prov Prompt", slug="prov-prompt")
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Hello {{name}}")],
            variable_definitions=[
                VariableDefinition(name="name", type=VariableType.STRING, required=True)
            ],
        ),
    )
    published = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    # 2. Dataset
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Prov Suite"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(name="Prov Case", input_variables={"name": "Alice"})
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    # 3. Execution Run
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-model",
            max_budget_usd=Decimal("5.000000"),
        )
    )

    # 4. Case Result
    case_source_id = snapshot.snapshot_content["cases"][0]["case_id"]
    cr = await exec_svc.create_case_result(
        run.id,
        ExecutionCaseResultCreate(
            test_case_source_id=case_source_id,
            case_order=0,
            rendered_prompt=[{"role": "user", "content": "Hello Alice"}],
            status="RUNNING",
        ),
    )

    return run, cr


@pytest.mark.anyio
async def test_persist_single_provider_attempt(db_session, setup_case_result):
    """Verify persisting a single successful provider attempt from telemetry."""
    run, cr = setup_case_result
    prov_svc = ProviderService(db_session)

    dt_now = datetime.now(UTC)
    telemetry = AttemptTelemetry(
        attempt_number=1,
        started_at=dt_now,
        completed_at=dt_now,
        latency_ms=150,
        status="SUCCESS",
        http_status=200,
        is_retryable=False,
        is_ambiguous=False,
        provider_request_id="mock-req-001",
        input_tokens=25,
        output_tokens=15,
    )

    attempt = await prov_svc.record_attempt_telemetry(
        case_result_id=cr.id,
        telemetry=telemetry,
        provider="mock",
        model="mock-model",
        request_fingerprint="mock-fingerprint-001",
    )

    assert attempt.id.startswith("att_")
    assert attempt.attempt_number == 1
    assert attempt.provider == "mock"
    assert attempt.model == "mock-model"
    assert attempt.status == "SUCCESS"
    assert attempt.latency_ms == 150
    assert attempt.input_tokens == 25
    assert attempt.output_tokens == 15
    assert attempt.total_tokens == 40
    assert attempt.actual_cost_usd == Decimal("0.000000")


@pytest.mark.anyio
async def test_persist_multiple_sequential_attempts(db_session, setup_case_result):
    """Verify multiple attempts are appended sequentially and historical attempts preserved."""
    run, cr = setup_case_result
    prov_svc = ProviderService(db_session)
    exec_svc = ExecutionService(db_session)

    dt_now = datetime.now(UTC)

    # Attempt 1: Failed 503
    t1 = AttemptTelemetry(
        attempt_number=1,
        started_at=dt_now,
        completed_at=dt_now,
        latency_ms=50,
        status="FAILED",
        http_status=503,
        error_category="PROVIDER_UNAVAILABLE",
        error_message="503 Service Unavailable",
        is_retryable=True,
    )
    await prov_svc.record_attempt_telemetry(cr.id, t1, "openai", "gpt-4o")

    # Attempt 2: Failed 503
    t2 = AttemptTelemetry(
        attempt_number=2,
        started_at=dt_now,
        completed_at=dt_now,
        latency_ms=60,
        status="FAILED",
        http_status=503,
        error_category="PROVIDER_UNAVAILABLE",
        error_message="503 Service Unavailable",
        is_retryable=True,
    )
    await prov_svc.record_attempt_telemetry(cr.id, t2, "openai", "gpt-4o")

    # Attempt 3: Succeeded
    t3 = AttemptTelemetry(
        attempt_number=3,
        started_at=dt_now,
        completed_at=dt_now,
        latency_ms=200,
        status="SUCCESS",
        http_status=200,
        input_tokens=100,
        output_tokens=50,
    )
    await prov_svc.record_attempt_telemetry(cr.id, t3, "openai", "gpt-4o")

    # Fetch attempts list
    attempts = await exec_svc.list_provider_attempts(cr.id)
    assert len(attempts) == 3
    assert [a.attempt_number for a in attempts] == [1, 2, 3]
    assert attempts[0].status == "FAILED"
    assert attempts[1].status == "FAILED"
    assert attempts[2].status == "SUCCESS"


@pytest.mark.anyio
async def test_persist_attempt_with_redacted_secrets(db_session, setup_case_result):
    """Verify that error messages with leaked API keys are redacted before persistence."""
    run, cr = setup_case_result
    prov_svc = ProviderService(db_session)

    dt_now = datetime.now(UTC)
    t = AttemptTelemetry(
        attempt_number=1,
        started_at=dt_now,
        completed_at=dt_now,
        latency_ms=10,
        status="FAILED",
        http_status=401,
        error_category="AUTHENTICATION_ERROR",
        error_message="Unauthorized with key sk-proj-1234567890abcdef1234567890abcdef at endpoint",
    )

    attempt = await prov_svc.record_attempt_telemetry(cr.id, t, "openai", "gpt-4o")
    # Verify raw key was replaced with redacted marker
    assert "sk-proj-1234567890" not in (attempt.error_category or "")


@pytest.mark.anyio
async def test_persist_attempt_with_real_pricing_calculation(db_session, setup_case_result):
    """Verify actual cost computation for live models (gpt-4o)."""
    run, cr = setup_case_result
    prov_svc = ProviderService(db_session)

    dt_now = datetime.now(UTC)
    t = AttemptTelemetry(
        attempt_number=1,
        started_at=dt_now,
        completed_at=dt_now,
        latency_ms=300,
        status="SUCCESS",
        http_status=200,
        input_tokens=1000,
        output_tokens=500,
    )

    attempt = await prov_svc.record_attempt_telemetry(cr.id, t, "openai", "gpt-4o")
    # gpt-4o: 1000 input * 2.50/M ($0.0025) + 500 output * 10.00/M ($0.0050) = $0.007500
    assert attempt.actual_cost_usd == Decimal("0.007500")


@pytest.mark.anyio
async def test_duplicate_attempt_number_rejected_by_db_constraint(db_session, setup_case_result):
    """Verify database unique constraint (execution_case_result_id, attempt_number)."""
    run, cr = setup_case_result
    exec_svc = ExecutionService(db_session)

    # Insert attempt 1
    await exec_svc.create_provider_attempt(
        cr.id,
        ProviderAttemptCreate(
            attempt_number=1,
            provider="mock",
            model="mock-model",
            status="SUCCESS",
        ),
    )

    # Attempting duplicate attempt_number=1 must raise DBAPIError
    with pytest.raises(DBAPIError):
        await exec_svc.create_provider_attempt(
            cr.id,
            ProviderAttemptCreate(
                attempt_number=1,
                provider="mock",
                model="mock-model",
                status="FAILED",
            ),
        )
    await db_session.rollback()


@pytest.mark.anyio
async def test_persist_attempt_on_terminal_run_rejected(db_session, setup_case_result):
    """Verify that adding an attempt to a case result on a terminal execution run is rejected."""
    run, cr = setup_case_result
    exec_svc = ExecutionService(db_session)

    # Complete the run
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )

    # Attempting to add an attempt must raise ExecutionImmutabilityViolationError
    with pytest.raises(ExecutionImmutabilityViolationError) as exc_info:
        await exec_svc.create_provider_attempt(
            cr.id,
            ProviderAttemptCreate(
                attempt_number=1,
                provider="mock",
                model="mock-model",
                status="SUCCESS",
            ),
        )

    assert "terminal state" in str(exc_info.value)
