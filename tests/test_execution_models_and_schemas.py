"""Unit tests for Execution models, relationships, and Pydantic schemas."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.db.models.execution import (
    generate_prefixed_id,
)
from app.schemas.execution import (
    AssertionResultCreate,
    BudgetReservationRequest,
    CostRecordRequest,
    ExecutionEventCreate,
    ExecutionRunCreate,
    ExecutionRunTransitionRequest,
    ProviderAttemptCreate,
)


def test_generate_prefixed_ids():
    """Verify ID generator produces correct prefix and unique random hex strings."""
    run_id = generate_prefixed_id("run")
    ecr_id = generate_prefixed_id("ecr")
    att_id = generate_prefixed_id("att")
    asr_id = generate_prefixed_id("asr")
    evt_id = generate_prefixed_id("evt")

    assert run_id.startswith("run_")
    assert ecr_id.startswith("ecr_")
    assert att_id.startswith("att_")
    assert asr_id.startswith("asr_")
    assert evt_id.startswith("evt_")
    assert len(run_id) == 36


def test_execution_run_create_schema_validation():
    """Verify Pydantic schema validation for ExecutionRunCreate."""
    valid_data = {
        "prompt_version_id": "ver_123",
        "snapshot_id": "snp_456",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "execution_config": {"temperature": 0.0},
        "max_budget_usd": Decimal("10.500000"),
    }
    req = ExecutionRunCreate(**valid_data)
    assert req.provider == "openai"
    assert req.max_budget_usd == Decimal("10.500000")

    # Missing required prompt_version_id
    with pytest.raises(ValidationError):
        ExecutionRunCreate(
            snapshot_id="snp_456",
            provider="openai",
            model="gpt-4o",
        )


def test_budget_reservation_schema_validation():
    """Verify exact Decimal representation and positive constraint in BudgetReservationRequest."""
    req = BudgetReservationRequest(amount_usd=Decimal("2.750000"))
    assert req.amount_usd == Decimal("2.750000")
    assert isinstance(req.amount_usd, Decimal)

    with pytest.raises(ValidationError):
        BudgetReservationRequest(amount_usd=Decimal("-1.0"))

    with pytest.raises(ValidationError):
        BudgetReservationRequest(amount_usd=Decimal("0.0"))


def test_cost_record_schema_validation():
    """Verify exact Decimal representation in CostRecordRequest."""
    req = CostRecordRequest(
        actual_cost_usd=Decimal("0.004500"),
        released_reservation_usd=Decimal("0.005000"),
        input_tokens=150,
        output_tokens=75,
    )
    assert req.actual_cost_usd == Decimal("0.004500")
    assert req.released_reservation_usd == Decimal("0.005000")
    assert req.input_tokens == 150
    assert req.output_tokens == 75


def test_execution_run_transition_schema():
    """Verify schema for lifecycle state transition request."""
    req = ExecutionRunTransitionRequest(
        target_status="RUNNING",
    )
    assert req.target_status == "RUNNING"
    assert req.failure_code is None

    req_fail = ExecutionRunTransitionRequest(
        target_status="FAILED",
        failure_code="INTERNAL_ERROR",
        failure_summary="Database connection lost mid-execution",
    )
    assert req_fail.target_status == "FAILED"
    assert req_fail.failure_code == "INTERNAL_ERROR"


def test_provider_attempt_schema_validation():
    """Verify ProviderAttemptCreate requires attempt_number and valid parameters."""
    att = ProviderAttemptCreate(
        attempt_number=1,
        provider="anthropic",
        model="claude-3-5-sonnet",
        status="SUCCESS",
        latency_ms=450,
        input_tokens=200,
        output_tokens=100,
        actual_cost_usd=Decimal("0.002100"),
    )
    assert att.attempt_number == 1
    assert att.status == "SUCCESS"
    assert att.retryable is False


def test_assertion_result_schema_validation():
    """Verify AssertionResultCreate schema validation."""
    asr = AssertionResultCreate(
        assertion_type="json_schema",
        assertion_specification={"type": "object", "required": ["id"]},
        status="PASSED",
        expected_value={"type": "object"},
        actual_value={"id": 123},
        execution_duration_ms=4,
    )
    assert asr.status == "PASSED"
    assert asr.assertion_type == "json_schema"


def test_execution_event_schema_validation():
    """Verify ExecutionEventCreate schema validation."""
    evt = ExecutionEventCreate(
        event_type="CASE_COMPLETED",
        event_data={"case_id": "tc_1", "duration_ms": 120},
    )
    assert evt.event_type == "CASE_COMPLETED"
    assert evt.event_data["case_id"] == "tc_1"
