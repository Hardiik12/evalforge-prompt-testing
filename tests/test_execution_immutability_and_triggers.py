"""Tests for database triggers, ORM immutability hooks, cascade semantics, and secret scanning."""

from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.exceptions import (
    ExecutionImmutabilityViolationError,
    SecretDetectedError,
)
from app.db.models.execution import (
    AssertionResult,
    ExecutionCaseResult,
    ExecutionEvent,
    ExecutionRun,
    ProviderAttempt,
)
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    AssertionResultCreate,
    ExecutionCaseResultCreate,
    ExecutionEventCreate,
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


@pytest.fixture
async def setup_execution_run(db_session):
    prompt_svc = PromptService(db_session)
    dataset_svc = DatasetService(db_session)
    exec_svc = ExecutionService(db_session)

    # 1. Prompt
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(
            slug="immutability-prompt",
            name="Immutability Prompt",
            description="Testing triggers and immutability",
        )
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[
                MessageTemplate(role="system", template="You are a strict validator."),
                MessageTemplate(role="user", template="Echo {{input}}"),
            ],
            variable_definitions=[
                VariableDefinition(name="input", type=VariableType.STRING, required=True),
            ],
        ),
    )
    published = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    # 2. Dataset
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Trigger Suite"))
    case = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Case 1",
            input_variables={"input": "test-data"},
        )
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    # 3. Execution Run
    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=published.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("2.000000"),
        )
    )

    return published, snapshot, run


@pytest.mark.anyio
async def test_sqlite_trigger_rejects_direct_sql_update_on_terminal_run(
    db_session, setup_execution_run
):
    """Verify SQLite trigger aborts direct raw SQL updates on terminal execution runs."""
    _, _, run = setup_execution_run
    exec_svc = ExecutionService(db_session)

    # Transition to RUNNING then COMPLETED
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )

    # Attempt direct raw SQL update bypassing ORM
    with pytest.raises(DBAPIError) as exc_info:
        await db_session.execute(
            text("UPDATE execution_runs SET model = 'gpt-5-tampered' WHERE id = :run_id"),
            {"run_id": run.id},
        )
        await db_session.commit()

    err_msg = str(exc_info.value).upper()
    assert "IMMUTABILITY_VIOLATION" in err_msg or "ABORT" in err_msg


@pytest.mark.anyio
async def test_sqlite_trigger_rejects_delete_prompt_version_with_executions(
    db_session, setup_execution_run
):
    """Verify deleting a prompt version referenced by an execution run is blocked by trigger or FK."""
    published_ver, _, _ = setup_execution_run

    with pytest.raises(DBAPIError) as exc_info:
        await db_session.execute(
            text("DELETE FROM prompt_versions WHERE id = :ver_id"),
            {"ver_id": published_ver.id},
        )
        await db_session.commit()

    err_msg = str(exc_info.value).upper()
    assert "IMMUTABILITY_VIOLATION" in err_msg or "FOREIGN KEY" in err_msg or "ABORT" in err_msg


@pytest.mark.anyio
async def test_sqlite_trigger_rejects_delete_snapshot_with_executions(
    db_session, setup_execution_run
):
    """Verify deleting a snapshot referenced by an execution run is blocked by trigger or FK."""
    _, snapshot, _ = setup_execution_run

    with pytest.raises(DBAPIError) as exc_info:
        await db_session.execute(
            text("DELETE FROM suite_snapshots WHERE id = :snp_id"),
            {"snp_id": snapshot.id},
        )
        await db_session.commit()

    err_msg = str(exc_info.value).upper()
    assert "IMMUTABILITY_VIOLATION" in err_msg or "FOREIGN KEY" in err_msg or "ABORT" in err_msg


@pytest.mark.anyio
async def test_orm_listener_rejects_update_on_terminal_run(db_session, setup_execution_run):
    """Verify SQLAlchemy before_update hook raises ExecutionImmutabilityViolationError."""
    _, _, run = setup_execution_run
    exec_svc = ExecutionService(db_session)

    # Transition to CANCELLED
    await exec_svc.transition_execution_status(
        run.id,
        ExecutionRunTransitionRequest(
            target_status="CANCELLED",
            failure_code="USER_ABORT",
            failure_summary="User cancelled run.",
        ),
    )

    # Invalidate session cache and reload run
    run_loaded = await exec_svc.get_execution_run(run.id)
    assert run_loaded.status == "CANCELLED"

    # Try modifying an attribute in Python and saving
    run_loaded.model = "claude-3-opus"
    with pytest.raises(ExecutionImmutabilityViolationError) as exc_info:
        await db_session.commit()

    assert "terminal state" in str(exc_info.value)
    await db_session.rollback()


@pytest.mark.anyio
async def test_cascade_delete_execution_run(db_session, setup_execution_run):
    """Verify that deleting an ExecutionRun cascades to case results, attempts, assertions, and events."""
    _, snapshot, run = setup_execution_run
    exec_svc = ExecutionService(db_session)

    # 1. Create Case Result
    case_source_id = snapshot.snapshot_content["cases"][0]["case_id"]
    case_res = await exec_svc.create_case_result(
        run.id,
        ExecutionCaseResultCreate(
            test_case_source_id=case_source_id,
            case_order=0,
            rendered_prompt=[{"role": "user", "content": "Echo test-data"}],
            status="SUCCESS",
            response_content="test-data echoed",
            input_tokens=10,
            output_tokens=5,
            latency_ms=120,
            actual_cost_usd=Decimal("0.000150"),
        ),
    )

    # 2. Create Provider Attempt
    att = await exec_svc.create_provider_attempt(
        case_res.id,
        ProviderAttemptCreate(
            provider="openai",
            model="gpt-4o",
            attempt_number=1,
            status="SUCCESS",
            http_status=200,
            latency_ms=120,
            input_tokens=10,
            output_tokens=5,
            actual_cost_usd=Decimal("0.000150"),
        ),
    )

    # 3. Create Assertion Result
    asr = await exec_svc.create_assertion_result(
        case_res.id,
        AssertionResultCreate(
            assertion_type="EXACT_MATCH",
            assertion_specification={"expected": "test-data echoed"},
            status="PASSED",
            score=1.0,
            actual_value="test-data echoed",
        ),
    )

    # 4. Create Event
    evt = await exec_svc.create_execution_event(
        run.id,
        ExecutionEventCreate(
            execution_run_id=run.id,
            execution_case_result_id=case_res.id,
            event_type="CASE_EXECUTION_COMPLETED",
            event_data={"order": 0, "status": "SUCCESS"},
        ),
    )

    # Verify all records exist
    assert (
        await db_session.execute(
            select(ExecutionCaseResult).where(ExecutionCaseResult.id == case_res.id)
        )
    ).scalar_one_or_none() is not None
    assert (
        await db_session.execute(select(ProviderAttempt).where(ProviderAttempt.id == att.id))
    ).scalar_one_or_none() is not None
    assert (
        await db_session.execute(select(AssertionResult).where(AssertionResult.id == asr.id))
    ).scalar_one_or_none() is not None
    assert (
        await db_session.execute(select(ExecutionEvent).where(ExecutionEvent.id == evt.id))
    ).scalar_one_or_none() is not None

    # Delete the ExecutionRun directly
    await db_session.delete(run)
    await db_session.commit()

    # Verify everything cascaded
    assert (
        await db_session.execute(select(ExecutionRun).where(ExecutionRun.id == run.id))
    ).scalar_one_or_none() is None
    assert (
        await db_session.execute(
            select(ExecutionCaseResult).where(ExecutionCaseResult.id == case_res.id)
        )
    ).scalar_one_or_none() is None
    assert (
        await db_session.execute(select(ProviderAttempt).where(ProviderAttempt.id == att.id))
    ).scalar_one_or_none() is None
    assert (
        await db_session.execute(select(AssertionResult).where(AssertionResult.id == asr.id))
    ).scalar_one_or_none() is None
    assert (
        await db_session.execute(select(ExecutionEvent).where(ExecutionEvent.id == evt.id))
    ).scalar_one_or_none() is None


@pytest.mark.anyio
async def test_parent_deletion_sets_child_parent_id_null(db_session, setup_execution_run):
    """Verify that deleting a parent execution run nullifies parent_execution_id without deleting child."""
    published_ver, snapshot, parent_run = setup_execution_run
    exec_svc = ExecutionService(db_session)

    # Create child execution run
    child_run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            parent_execution_id=parent_run.id,
            prompt_version_id=published_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o-mini",
        )
    )
    assert child_run.parent_execution_id == parent_run.id

    # Delete parent execution run
    await db_session.delete(parent_run)
    await db_session.commit()

    # Refresh child run
    await db_session.refresh(child_run)
    assert child_run.parent_execution_id is None


@pytest.mark.anyio
async def test_secret_detection_in_execution_events(db_session, setup_execution_run):
    """Verify that attempt to log API secrets into execution events is strictly blocked."""
    _, _, run = setup_execution_run
    exec_svc = ExecutionService(db_session)

    # Attempt logging with secret
    with pytest.raises(SecretDetectedError) as exc_info:
        await exec_svc.create_execution_event(
            run.id,
            ExecutionEventCreate(
                execution_run_id=run.id,
                event_type="DISPATCH_METADATA",
                event_data={
                    "model": "gpt-4o",
                    "auth_header": "Bearer sk-proj-1234567890abcdef1234567890abcdef",
                },
            ),
        )

    assert "secrets detected" in str(exc_info.value).lower()

    # Verify no events were persisted with that type
    res = await exec_svc.list_execution_events(run.id)
    dispatch_events = [e for e in res if e.event_type == "DISPATCH_METADATA"]
    assert len(dispatch_events) == 0
