"""Unit and integration tests for financial budget accounting and atomic reservation."""

from decimal import Decimal

import pytest

from app.core.exceptions import (
    BudgetExceededError,
    ExecutionImmutabilityViolationError,
)
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    CostRecordRequest,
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
async def published_prompt_and_snapshot(db_session):
    prompt_svc = PromptService(db_session)
    dataset_svc = DatasetService(db_session)

    # 1. Prompt
    family = await prompt_svc.create_prompt_family(
        PromptFamilyCreate(
            slug="budget-test-prompt",
            name="Budget Test Prompt",
            description="Prompt for budget tests",
        )
    )
    v1 = await prompt_svc.create_prompt_version(
        family.id,
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[
                MessageTemplate(role="system", template="You are a helpful assistant."),
                MessageTemplate(role="user", template="Hello {{name}}"),
            ],
            variable_definitions=[
                VariableDefinition(name="name", type=VariableType.STRING, required=True),
            ],
        ),
    )
    published = await prompt_svc.publish_prompt_version(family.id, v1.version_number)

    # 2. Test Suite & Case
    suite = await dataset_svc.create_test_suite(
        TestSuiteCreate(name="Budget Test Suite", description="Suite for budget tests")
    )
    case = await dataset_svc.create_test_case(
        TestCaseCreate(
            name="Case 1",
            input_variables={"name": "Alice"},
            tags=["budget"],
        )
    )
    await dataset_svc.add_case_to_suite(suite.id, case.id)
    snapshot = await dataset_svc.create_snapshot(suite.id, fingerprint_version="V2")

    return published, snapshot


@pytest.mark.anyio
async def test_exact_decimal_accounting(db_session, published_prompt_and_snapshot):
    """Verify that financial values retain exact micro-cent precision without float artifacts."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("1.000000"),
        )
    )
    assert run.max_budget_usd == Decimal("1.000000")
    assert run.reserved_budget_usd == Decimal("0.000000")
    assert run.actual_cost_usd == Decimal("0.000000")

    # Reserve 3 exact fractional increments
    run = await exec_svc.reserve_budget(run.id, Decimal("0.000001"))
    assert run.reserved_budget_usd == Decimal("0.000001")

    run = await exec_svc.reserve_budget(run.id, Decimal("0.000002"))
    assert run.reserved_budget_usd == Decimal("0.000003")

    run = await exec_svc.reserve_budget(run.id, Decimal("0.123456"))
    assert run.reserved_budget_usd == Decimal("0.123459")


@pytest.mark.anyio
async def test_reserve_budget_within_cap(db_session, published_prompt_and_snapshot):
    """Verify standard incremental reservations within max budget."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("2.500000"),
        )
    )

    run = await exec_svc.reserve_budget(run.id, Decimal("1.000000"))
    assert run.reserved_budget_usd == Decimal("1.000000")

    run = await exec_svc.reserve_budget(run.id, Decimal("1.250000"))
    assert run.reserved_budget_usd == Decimal("2.250000")


@pytest.mark.anyio
async def test_reserve_budget_exceeds_cap(db_session, published_prompt_and_snapshot):
    """Verify that reserving beyond max_budget_usd raises BudgetExceededError."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("1.000000"),
        )
    )

    # Reserve 0.8
    run = await exec_svc.reserve_budget(run.id, Decimal("0.800000"))
    assert run.reserved_budget_usd == Decimal("0.800000")

    # Attempting to reserve 0.25 (total 1.05 > 1.00) must fail
    with pytest.raises(BudgetExceededError) as exc_info:
        await exec_svc.reserve_budget(run.id, Decimal("0.250000"))
    assert "exceeds remaining budget" in str(exc_info.value)

    # Verify state remained unchanged
    run_refreshed = await exec_svc.get_execution_run(run.id)
    assert run_refreshed.reserved_budget_usd == Decimal("0.800000")


@pytest.mark.anyio
async def test_reserve_budget_exact_boundary(db_session, published_prompt_and_snapshot):
    """Verify that reserving exactly up to max_budget_usd succeeds, but any excess fails."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("0.500000"),
        )
    )

    # Exact reservation to reach cap
    run = await exec_svc.reserve_budget(run.id, Decimal("0.500000"))
    assert run.reserved_budget_usd == Decimal("0.500000")

    # Minimal excess of 0.000001 must fail
    with pytest.raises(BudgetExceededError):
        await exec_svc.reserve_budget(run.id, Decimal("0.000001"))


@pytest.mark.anyio
async def test_reserve_budget_uncapped_run(db_session, published_prompt_and_snapshot):
    """Verify that an uncapped run (max_budget_usd=None) allows arbitrary reservations."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=None,
        )
    )
    assert run.max_budget_usd is None

    run = await exec_svc.reserve_budget(run.id, Decimal("50.000000"))
    assert run.reserved_budget_usd == Decimal("50.000000")

    run = await exec_svc.reserve_budget(run.id, Decimal("100.250000"))
    assert run.reserved_budget_usd == Decimal("150.250000")


@pytest.mark.anyio
async def test_record_cost_and_release_reservation(db_session, published_prompt_and_snapshot):
    """Verify recording cost updates actual_cost_usd and releases reserved_budget_usd."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("5.000000"),
        )
    )

    # Initial reservation of 1.000000
    await exec_svc.reserve_budget(run.id, Decimal("1.000000"))

    # Record actual cost: 0.150000, releasing 0.500000 reserved
    cost_req = CostRecordRequest(
        actual_cost_usd=Decimal("0.150000"),
        released_reservation_usd=Decimal("0.500000"),
        input_tokens=150,
        output_tokens=75,
    )
    run = await exec_svc.record_cost(run.id, cost_req)

    assert run.actual_cost_usd == Decimal("0.150000")
    assert run.reserved_budget_usd == Decimal("0.500000")
    assert run.total_input_tokens == 150
    assert run.total_output_tokens == 75
    assert run.total_tokens == 225

    # Record second cost: 0.200000, releasing remaining 0.500000 reserved
    cost_req_2 = CostRecordRequest(
        actual_cost_usd=Decimal("0.200000"),
        released_reservation_usd=Decimal("0.500000"),
        input_tokens=200,
        output_tokens=100,
    )
    run = await exec_svc.record_cost(run.id, cost_req_2)

    assert run.actual_cost_usd == Decimal("0.350000")
    assert run.reserved_budget_usd == Decimal("0.000000")
    assert run.total_input_tokens == 350
    assert run.total_output_tokens == 175
    assert run.total_tokens == 525


@pytest.mark.anyio
async def test_record_cost_release_more_than_reserved_clamps_to_zero(
    db_session, published_prompt_and_snapshot
):
    """Verify that releasing more than reserved clamps to 0 rather than negative."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("2.000000"),
        )
    )
    await exec_svc.reserve_budget(run.id, Decimal("0.200000"))

    # Attempt to release 0.500000 when only 0.200000 is reserved
    cost_req = CostRecordRequest(
        actual_cost_usd=Decimal("0.250000"),
        released_reservation_usd=Decimal("0.500000"),
        input_tokens=50,
        output_tokens=50,
    )
    run = await exec_svc.record_cost(run.id, cost_req)
    assert run.reserved_budget_usd == Decimal("0.000000")
    assert run.actual_cost_usd == Decimal("0.250000")


@pytest.mark.anyio
async def test_reserve_budget_terminal_run_forbidden(db_session, published_prompt_and_snapshot):
    """Verify that reserving budget on a terminal run is rejected by immutability enforcement."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("1.000000"),
        )
    )

    # Transition to RUNNING then COMPLETED
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="RUNNING")
    )
    await exec_svc.transition_execution_status(
        run.id, ExecutionRunTransitionRequest(target_status="COMPLETED")
    )

    with pytest.raises(ExecutionImmutabilityViolationError) as exc_info:
        await exec_svc.reserve_budget(run.id, Decimal("0.100000"))
    assert "terminal state" in str(exc_info.value)


@pytest.mark.anyio
async def test_reserve_budget_negative_or_zero_rejected(db_session, published_prompt_and_snapshot):
    """Verify that non-positive reservations are rejected at service level."""
    prompt_ver, snapshot = published_prompt_and_snapshot
    exec_svc = ExecutionService(db_session)

    run = await exec_svc.create_execution_run(
        ExecutionRunCreate(
            prompt_version_id=prompt_ver.id,
            snapshot_id=snapshot.id,
            provider="openai",
            model="gpt-4o",
            max_budget_usd=Decimal("1.000000"),
        )
    )

    with pytest.raises(ValueError):
        await exec_svc.reserve_budget(run.id, Decimal("0.000000"))

    with pytest.raises(ValueError):
        await exec_svc.reserve_budget(run.id, Decimal("-0.500000"))
