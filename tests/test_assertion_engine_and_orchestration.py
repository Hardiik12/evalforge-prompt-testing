"""Tests for AssertionEngine orchestration, registry, dependency handling, and secret redaction."""

import pytest

from app.core.assertion.engine import AssertionEngine
from app.core.assertion.exceptions import EvaluatorNotFoundError
from app.core.assertion.types import AssertionStatus


@pytest.mark.anyio
async def test_assertion_registry_registration_and_lookup():
    engine = AssertionEngine()
    registered = engine.registry.list_registered_types()
    assert "exact_match" in registered
    assert "contains" in registered
    assert "not_contains" in registered
    assert "regex" in registered
    assert "json_validity" in registered
    assert "json_schema" in registered
    assert "required_keys" in registered
    assert "numeric_tolerance" in registered
    assert len(registered) == 8

    # Lookup existing
    ev = engine.registry.get("exact_match")
    assert ev.evaluator_type == "exact_match"

    # Lookup missing raises EvaluatorNotFoundError
    with pytest.raises(EvaluatorNotFoundError):
        engine.registry.get("non_existent_type")


@pytest.mark.anyio
async def test_assertion_engine_unknown_type_produces_error():
    engine = AssertionEngine()
    res = await engine.evaluate_single(
        actual_output="hello",
        specification={"assertion_type": "quantum_fuzzy_match", "param": 1},
    )
    assert res.status == AssertionStatus.ERROR
    assert res.score == 0.0
    assert "Unknown assertion type 'quantum_fuzzy_match'" in (res.failure_message or "")


@pytest.mark.anyio
async def test_assertion_engine_invalid_spec_produces_error():
    engine = AssertionEngine()
    # Missing required 'expected' for exact_match
    res = await engine.evaluate_single(
        actual_output="hello",
        specification={"assertion_type": "exact_match"},
    )
    assert res.status == AssertionStatus.ERROR
    assert "Invalid specification" in (res.failure_message or "")


@pytest.mark.anyio
async def test_assertion_engine_suite_evaluation_independent():
    engine = AssertionEngine()
    specs = [
        {"assertion_type": "contains", "substring": "apple"},
        {"assertion_type": "not_contains", "prohibited_substring": "banana"},
        {"assertion_type": "exact_match", "expected": "apple pie"},
    ]
    results = await engine.evaluate_suite("apple pie", specs)
    assert len(results) == 3
    assert results[0].status == AssertionStatus.PASSED
    assert results[1].status == AssertionStatus.PASSED
    assert results[2].status == AssertionStatus.PASSED


@pytest.mark.anyio
async def test_assertion_engine_dependency_chaining_skips_downstream():
    """Verify that when parent assertion fails, child assertion with depends_on is marked SKIPPED."""
    engine = AssertionEngine()
    specs = [
        {"name": "check_valid_json", "assertion_type": "json_validity"},
        {
            "name": "check_schema",
            "assertion_type": "json_schema",
            "depends_on": "check_valid_json",
            "schema": {"type": "object", "required": ["id"]},
        },
    ]
    # Input is invalid JSON -> check_valid_json will FAIL, and check_schema must be SKIPPED
    results = await engine.evaluate_suite("Invalid Non-JSON text", specs)
    assert len(results) == 2
    assert results[0].status == AssertionStatus.FAILED
    assert results[1].status == AssertionStatus.SKIPPED
    assert "Skipped: parent assertion 'check_valid_json' did not pass" in (
        results[1].failure_message or ""
    )
    assert results[1].execution_duration_ms == 0


@pytest.mark.anyio
async def test_assertion_engine_stop_on_error():
    """Verify that when stop_on_error=True, an ERROR status causes subsequent assertions to be SKIPPED."""
    engine = AssertionEngine()
    specs = [
        {"assertion_type": "unknown_type_causes_error"},
        {"assertion_type": "contains", "substring": "world"},
    ]
    results = await engine.evaluate_suite("hello world", specs, stop_on_error=True)
    assert len(results) == 2
    assert results[0].status == AssertionStatus.ERROR
    assert results[1].status == AssertionStatus.SKIPPED


@pytest.mark.anyio
async def test_assertion_engine_secret_redaction_in_diagnostics():
    """Verify that sensitive API keys in completion outputs or failure messages are redacted."""
    engine = AssertionEngine()
    secret_output = "Error with api key sk-proj-1234567890abcdef1234567890abcdef"
    spec = {"assertion_type": "exact_match", "expected": "Clean success"}

    res = await engine.evaluate_single(secret_output, spec)
    assert res.status == AssertionStatus.FAILED
    assert "sk-proj-1234567890" not in (res.actual_value or "")
    assert "[REDACTED_OPENAI_PROJECT_KEY]" in (
        res.actual_value or ""
    ) or "[REDACTED_OPENAI_API_KEY]" in (res.actual_value or "")


@pytest.mark.anyio
async def test_assertion_engine_deterministic_reproducibility():
    """Verify identical inputs and specifications produce bit-for-bit identical outcomes."""
    engine = AssertionEngine()
    spec = {
        "assertion_type": "numeric_tolerance",
        "expected": 42.0,
        "tolerance": 0.5,
    }
    input_val = "42.125"

    res1 = await engine.evaluate_single(input_val, spec)
    res2 = await engine.evaluate_single(input_val, spec)

    assert res1.status == res2.status == AssertionStatus.PASSED
    assert res1.score == res2.score == 1.0
    assert res1.actual_value == res2.actual_value
    assert res1.expected_value == res2.expected_value
    assert res1.failure_message == res2.failure_message is None
