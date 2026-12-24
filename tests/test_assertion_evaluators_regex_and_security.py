"""Tests for Regex assertion evaluator, ReDoS timeout protection, and security boundaries."""

import time

import pytest

from app.core.assertion.evaluators.regex import RegexEvaluator
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionStatus


@pytest.mark.anyio
async def test_regex_search_success():
    evaluator = RegexEvaluator()
    spec = evaluator.validate_specification(
        {"pattern": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,7}\b"}
    )
    res = await evaluator.evaluate(
        "Contact us at support@evalforge.io for help.", spec, AssertionContext()
    )
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_regex_search_failure():
    evaluator = RegexEvaluator()
    spec = evaluator.validate_specification({"pattern": r"^Error \d{3}:"})
    res = await evaluator.evaluate("Success: 200 OK", spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
    assert "failed to match completion" in (res.failure_message or "")


@pytest.mark.anyio
async def test_regex_flags_ignorecase_and_multiline():
    evaluator = RegexEvaluator()
    spec = evaluator.validate_specification(
        {
            "pattern": r"^hello",
            "flags": ["IGNORECASE", "MULTILINE"],
            "match_type": "search",
        }
    )
    text = "First line\nHELLO from line 2\nThird line"
    res = await evaluator.evaluate(text, spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED


@pytest.mark.anyio
async def test_regex_fullmatch_mode():
    evaluator = RegexEvaluator()
    spec = evaluator.validate_specification(
        {
            "pattern": r"\d{4}-\d{2}-\d{2}",
            "match_type": "fullmatch",
        }
    )
    # Exact match passes
    res_pass = await evaluator.evaluate("2026-11-10", spec, AssertionContext())
    assert res_pass.status == AssertionStatus.PASSED

    # Partial match fails in fullmatch mode
    res_fail = await evaluator.evaluate("Date: 2026-11-10 (today)", spec, AssertionContext())
    assert res_fail.status == AssertionStatus.FAILED


@pytest.mark.anyio
async def test_regex_malformed_pattern_rejection():
    evaluator = RegexEvaluator()
    with pytest.raises(InvalidSpecificationError) as exc_info:
        evaluator.validate_specification({"pattern": "[unclosed bracket"})
    assert "Malformed regex pattern" in str(exc_info.value)


@pytest.mark.anyio
async def test_regex_unsupported_flag_rejection():
    evaluator = RegexEvaluator()
    with pytest.raises(InvalidSpecificationError) as exc_info:
        evaluator.validate_specification({"pattern": "abc", "flags": ["INVALID_FLAG"]})
    assert "Unsupported regex flag" in str(exc_info.value)


@pytest.mark.anyio
async def test_regex_invalid_match_type():
    evaluator = RegexEvaluator()
    with pytest.raises(InvalidSpecificationError) as exc_info:
        evaluator.validate_specification({"pattern": "abc", "match_type": "partial_find"})
    assert "Invalid match_type" in str(exc_info.value)


@pytest.mark.anyio
async def test_regex_redos_catastrophic_backtracking_timeout_produces_error():
    """Verify that an exponential backtracking regex triggers a genuine timeout and produces status=ERROR."""
    evaluator = RegexEvaluator()
    # Classic catastrophic backtracking: (a|aa)+ against a string of 30 'a's ending with '!'
    spec = evaluator.validate_specification(
        {
            "pattern": r"^(a|aa)+$",
            "timeout_ms": 50,  # 50 milliseconds bounded execution
        }
    )
    pathological_input = "a" * 29 + "!"

    t0 = time.perf_counter()
    res = await evaluator.evaluate(pathological_input, spec, AssertionContext())
    t1 = time.perf_counter()
    duration_s = t1 - t0

    # Must produce status == ERROR (not FAILED!)
    assert res.status == AssertionStatus.ERROR
    assert res.score == 0.0
    assert "timed out after 50 ms" in (res.failure_message or "")
    assert "ReDoS" in (res.failure_message or "")

    # Execution duration must be tightly bounded around 50ms (well under 300ms)
    assert duration_s < 0.35, f"Execution took too long: {duration_s:.4f}s"


@pytest.mark.anyio
async def test_regex_no_arbitrary_python_code_execution():
    """Ensure that code injection attempts in patterns are evaluated as plain regexes and never executed."""
    evaluator = RegexEvaluator()
    malicious_pattern = r"__import__('os').system('echo pwned')"
    spec = evaluator.validate_specification({"pattern": malicious_pattern})
    res = await evaluator.evaluate("some normal response", spec, AssertionContext())
    # Should safely fail matching without executing
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
