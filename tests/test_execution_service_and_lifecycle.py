"""Tests for ExecutionService domain logic, identity verification, and lifecycle transitions."""

from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ExecutionImmutabilityViolationError,
    ExecutionVerificationError,
    InvalidStateTransitionError,
    PromptCompatibilityError,
    PromptNotExecutableError,
)
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    ExecutionRunCreate,
    ExecutionRunTransitionRequest,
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
async def published_prompt_and_snapshot(db_session: AsyncSession):
    """Seed a verified PUBLISHED prompt version and a frozen suite snapshot."""
    prompt_svc = PromptService(db_session)
    dataset_svc = DatasetService(db_session)

    # 1. Create family and version
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="Execution Test Prompt", slug="exec-test-prompt")
    )
    version = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[
                MessageTemplate(role="system", template="You are a helpful assistant."),
                MessageTemplate(role="user", template="Translate to French: {{ query }}"),
            ],
            variable_definitions=[
                VariableDefinition(name="query", type=VariableType.STRING, required=True),
            ],
        ),
    )
    # Publish version
    pub_version = await prompt_svc.publish_prompt_version(family.id, version.version_number)

    # 2. Create suite, case, and snapshot
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Execution Test Suite"))
    tc = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Translate Apple",
            input_variables={"query": "apple"},
            expected_outcomes={"french": "pomme"},
        )
    )
    await dataset_svc.add_case_to_suite(suite.id, tc.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    return pub_version, snapshot


@pytest.mark.anyio
async def test_create_execution_run_success(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify clean execution run creation with full verification and identity binding."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    req = ExecutionRunCreate(
        prompt_version_id=prompt_version.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="mock-gpt",
        execution_config={"temperature": 0.0, "max_tokens": 512},
        assertion_config={"exact_match": True},
        max_budget_usd=Decimal("5.000000"),
    )

    run = await exec_svc.create_execution_run(req)

    assert run.id.startswith("run_")
    assert run.status == "QUEUED"
    assert run.prompt_version_id == prompt_version.id
    assert run.prompt_fingerprint == prompt_version.prompt_fingerprint
    assert run.snapshot_id == snapshot.id
    assert run.dataset_fingerprint == snapshot.snapshot_fingerprint
    assert run.execution_fingerprint.startswith("EXEC_V1:")
    assert run.provider == "mock"
    assert run.model == "mock-gpt"
    assert run.max_budget_usd == Decimal("5.000000")
    assert run.reserved_budget_usd == Decimal("0.000000")
    assert run.actual_cost_usd == Decimal("0.000000")

    # Verify initial RUN_QUEUED event
    events = await exec_svc.list_execution_events(run.id)
    assert len(events) == 1
    assert events[0].event_type == "RUN_QUEUED"
    assert events[0].event_data["provider"] == "mock"


@pytest.mark.anyio
async def test_create_execution_rejects_draft_prompt(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify attempting to execute against a DRAFT prompt version raises PromptNotExecutableError."""
    _, snapshot = published_prompt_and_snapshot
    prompt_svc = PromptService(db_session)
    exec_svc = ExecutionService(db_session)

    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="Draft Fam", slug="draft-fam")
    )
    draft_ver = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="Hello {{ query }}")],
            variable_definitions=[VariableDefinition(name="query", type=VariableType.STRING)],
        ),
    )
    assert draft_ver.status == "DRAFT"

    req = ExecutionRunCreate(
        prompt_version_id=draft_ver.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="test-model",
    )

    with pytest.raises(PromptNotExecutableError) as exc_info:
        await exec_svc.create_execution_run(req)
    assert "DRAFT" in str(exc_info.value)


@pytest.mark.anyio
async def test_create_execution_rejects_deprecated_prompt(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify attempting to execute against a DEPRECATED prompt version raises PromptNotExecutableError."""
    prompt_version, snapshot = published_prompt_and_snapshot
    prompt_svc = PromptService(db_session)
    exec_svc = ExecutionService(db_session)

    # Deprecate the published version
    await prompt_svc.deprecate_prompt_version(
        prompt_version.prompt_family_id, prompt_version.version_number
    )

    req = ExecutionRunCreate(
        prompt_version_id=prompt_version.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="test-model",
    )

    with pytest.raises(PromptNotExecutableError) as exc_info:
        await exec_svc.create_execution_run(req)
    assert "DEPRECATED" in str(exc_info.value)


@pytest.mark.anyio
async def test_create_execution_rejects_variable_contract_mismatch(db_session: AsyncSession):
    """Verify prompt variable contract mismatch raises PromptCompatibilityError."""
    prompt_svc = PromptService(db_session)
    dataset_svc = DatasetService(db_session)
    exec_svc = ExecutionService(db_session)

    # Prompt requires 'user_input' and 'style'
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(name="Contract Fam", slug="contract-fam")
    )
    ver = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role="user", template="{{ user_input }} in {{ style }}")],
            variable_definitions=[
                VariableDefinition(name="user_input", type=VariableType.STRING, required=True),
                VariableDefinition(name="style", type=VariableType.STRING, required=True),
            ],
        ),
    )
    pub_ver = await prompt_svc.publish_prompt_version(family.id, ver.version_number)

    # Suite case only provides 'user_input', missing 'style'
    suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Incomplete Suite"))
    tc = await dataset_svc.create_test_case(
        TestCaseCreate(name="Missing Style Case", input_variables={"user_input": "hello"})
    )
    await dataset_svc.add_case_to_suite(suite.id, tc.id)
    snapshot = await dataset_svc.create_snapshot(suite.id)

    req = ExecutionRunCreate(
        prompt_version_id=pub_ver.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="m",
    )

    with pytest.raises(PromptCompatibilityError) as exc_info:
        await exec_svc.create_execution_run(req)
    assert "missing required variables" in str(exc_info.value).lower()
    assert "style" in str(exc_info.value)


@pytest.mark.anyio
async def test_create_execution_rejects_tampered_prompt_fingerprint(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify execution creation detects tampered prompt fingerprint."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    # Tamper stored fingerprint in memory instance
    prompt_version.prompt_fingerprint = (
        "PROMPT_V2:0000000000000000000000000000000000000000000000000000000000000000"
    )

    req = ExecutionRunCreate(
        prompt_version_id=prompt_version.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="m",
    )

    with pytest.raises(ExecutionVerificationError) as exc_info:
        await exec_svc.create_execution_run(req)
    assert "stored" in str(exc_info.value)
    assert "does not match recomputed" in str(exc_info.value)


@pytest.mark.anyio
async def test_create_execution_rejects_tampered_snapshot_fingerprint(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify execution creation detects tampered snapshot fingerprint."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    snapshot.snapshot_fingerprint = (
        "DATASET_V2:0000000000000000000000000000000000000000000000000000000000000000"
    )

    req = ExecutionRunCreate(
        prompt_version_id=prompt_version.id,
        snapshot_id=snapshot.id,
        provider="mock",
        model="m",
    )

    with pytest.raises(ExecutionVerificationError) as exc_info:
        await exec_svc.create_execution_run(req)
    assert "stored" in str(exc_info.value)
    assert "does not match recomputed" in str(exc_info.value)


@pytest.mark.anyio
async def test_execution_valid_lifecycle_transitions(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify QUEUED -> RUNNING -> COMPLETED state transitions with audit events."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_version.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="mock-gpt",
        )
    )
    assert run.status == "QUEUED"
    assert run.started_at is None
    assert run.completed_at is None

    # 1. QUEUED -> RUNNING
    run = await exec_svc.transition_execution_status(
        run.id,
        ExecutionRunTransitionRequest(target_status="RUNNING"),
    )
    assert run.status == "RUNNING"
    assert run.started_at is not None
    assert run.completed_at is None

    # 2. RUNNING -> COMPLETED
    run = await exec_svc.transition_execution_status(
        run.id,
        ExecutionRunTransitionRequest(target_status="COMPLETED"),
    )
    assert run.status == "COMPLETED"
    assert run.completed_at is not None

    events = await exec_svc.list_execution_events(run.id)
    event_types = [e.event_type for e in events]
    assert event_types == ["RUN_QUEUED", "STATE_RUNNING", "STATE_COMPLETED"]


@pytest.mark.anyio
async def test_execution_completed_with_failures_transition(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify RUNNING -> COMPLETED_WITH_FAILURES transition."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_version.id, snapshot_id=snapshot.id, provider="mock", model="m"
        )
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    run = await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED_WITH_FAILURES")
    )
    assert run.status == "COMPLETED_WITH_FAILURES"
    assert run.completed_at is not None


@pytest.mark.anyio
async def test_execution_failed_transition_with_diagnostics(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify RUNNING -> FAILED transition records failure_code and failure_summary."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_version.id, snapshot_id=snapshot.id, provider="mock", model="m"
        )
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    run = await exec_svc.transition_execution_status(
        run.id,
        ExecutionRunTransitionRequest(
            target_status="FAILED",
            failure_code="INTERNAL_EXCEPTION",
            failure_summary="Worker process crashed",
        ),
    )
    assert run.status == "FAILED"
    assert run.failure_code == "INTERNAL_EXCEPTION"
    assert run.failure_summary == "Worker process crashed"
    assert run.completed_at is not None


@pytest.mark.anyio
async def test_execution_cancellation_transitions(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify cancellation from QUEUED and from RUNNING."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    # Cancellation from QUEUED
    run1 = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_version.id, snapshot_id=snapshot.id, provider="mock", model="m"
        )
    )
    run1 = await exec_svc.transition_execution_status(
        run1.id, ExecutionRunTransitionRequest(target_status="CANCELLED")
    )
    assert run1.status == "CANCELLED"
    assert run1.cancellation_requested_at is not None

    # Cancellation from RUNNING
    run2 = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_version.id, snapshot_id=snapshot.id, provider="mock", model="m"
        )
    )
    await exec_svc.transition_execution_status(
        run2.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    run2 = await exec_svc.transition_execution_status(
        run2.id, ExecutionRunTransitionRequest(target_status="CANCELLED")
    )
    assert run2.status == "CANCELLED"


@pytest.mark.anyio
async def test_execution_invalid_state_transitions(
    db_session: AsyncSession, published_prompt_and_snapshot
):
    """Verify illegal transitions are rejected."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_version.id, snapshot_id=snapshot.id, provider="mock", model="m"
        )
    )

    # QUEUED -> COMPLETED (illegal: must go through RUNNING)
    with pytest.raises(InvalidStateTransitionError):
        await exec_svc.transition_execution_status(
            run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
        )

    # Move to RUNNING then COMPLETED
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )

    # COMPLETED -> RUNNING (terminal state cannot transition)
    with pytest.raises(ExecutionImmutabilityViolationError):
        await exec_svc.transition_execution_status(
            run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
        )


@pytest.mark.anyio
async def test_parent_execution_lineage(db_session: AsyncSession, published_prompt_and_snapshot):
    """Verify parent-child execution lineage tracking."""
    prompt_version, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    parent = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_version.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="m1",
        )
    )

    child = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_version.id,
            snapshot_id=snapshot.id,
            provider="mock",
            model="m1",
            parent_execution_id=parent.id,
        )
    )

    assert child.parent_execution_id == parent.id
