"""Tests for Lexical assertion evaluators: exact_match, contains, and not_contains."""

import pytest

from app.core.assertion.evaluators.contains import ContainsEvaluator
from app.core.assertion.evaluators.exact_match import ExactMatchEvaluator
from app.core.assertion.evaluators.not_contains import NotContainsEvaluator
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionStatus

# -----------------------------------------------------------------------------
# ExactMatchEvaluator Tests
# -----------------------------------------------------------------------------


@pytest.mark.anyio
async def test_exact_match_success_case_sensitive():
    evaluator = ExactMatchEvaluator()
    spec = evaluator.validate_specification({"expected": "Hello World", "case_sensitive": True})
    res = await evaluator.evaluate("Hello World", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0
    assert res.failure_message is None


@pytest.mark.anyio
async def test_exact_match_failure_case_sensitive():
    evaluator = ExactMatchEvaluator()
    spec = evaluator.validate_specification({"expected": "Hello World", "case_sensitive": True})
    res = await evaluator.evaluate("hello world", spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
    assert "strings differ at index 0" in (res.failure_message or "")


@pytest.mark.anyio
async def test_exact_match_success_case_insensitive():
    evaluator = ExactMatchEvaluator()
    spec = evaluator.validate_specification({"expected": "Hello World", "case_sensitive": False})
    res = await evaluator.evaluate("HELLO WORLD", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_exact_match_strip_whitespace():
    evaluator = ExactMatchEvaluator()
    spec = evaluator.validate_specification({"expected": "Target", "strip_whitespace": True})
    res = await evaluator.evaluate("  Target \n\t", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_exact_match_collapse_whitespace():
    evaluator = ExactMatchEvaluator()
    spec = evaluator.validate_specification(
        {"expected": "Hello   World\n\nFoo", "collapse_whitespace": True}
    )
    res = await evaluator.evaluate("Hello World Foo", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_exact_match_unicode_normalization():
    evaluator = ExactMatchEvaluator()
    # "é" can be composed (\u00e9) or decomposed ("e" + \u0301)
    composed = "café"
    decomposed = "cafe\u0301"
    assert composed != decomposed

    # Without normalization -> Fails
    spec_raw = evaluator.validate_specification({"expected": composed, "unicode_normalize": None})
    res_raw = await evaluator.evaluate(decomposed, spec_raw, AssertionContext())
    assert res_raw.status == AssertionStatus.FAILED

    # With NFC normalization -> Passes
    spec_nfc = evaluator.validate_specification({"expected": composed, "unicode_normalize": "NFC"})
    res_nfc = await evaluator.evaluate(decomposed, spec_nfc, AssertionContext())
    assert res_nfc.status == AssertionStatus.PASSED


@pytest.mark.anyio
async def test_exact_match_invalid_unicode_form():
    evaluator = ExactMatchEvaluator()
    with pytest.raises(InvalidSpecificationError):
        evaluator.validate_specification({"expected": "Test", "unicode_normalize": "INVALID_FORM"})


@pytest.mark.anyio
async def test_exact_match_empty_and_null_input():
    evaluator = ExactMatchEvaluator()
    spec = evaluator.validate_specification({"expected": "Non-empty"})
    res_empty = await evaluator.evaluate("", spec, AssertionContext())
    assert res_empty.status == AssertionStatus.FAILED

    spec_empty = evaluator.validate_specification({"expected": ""})
    res_match_empty = await evaluator.evaluate("", spec_empty, AssertionContext())
    assert res_match_empty.status == AssertionStatus.PASSED


# -----------------------------------------------------------------------------
# ContainsEvaluator Tests
# -----------------------------------------------------------------------------


@pytest.mark.anyio
async def test_contains_success():
    evaluator = ContainsEvaluator()
    spec = evaluator.validate_specification({"substring": "fox"})
    res = await evaluator.evaluate(
        "The quick brown fox jumps over the lazy dog", spec, AssertionContext()
    )
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_contains_failure():
    evaluator = ContainsEvaluator()
    spec = evaluator.validate_specification({"substring": "cat"})
    res = await evaluator.evaluate(
        "The quick brown fox jumps over the lazy dog", spec, AssertionContext()
    )
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
    assert "Expected substring 'cat' was not found" in (res.failure_message or "")


@pytest.mark.anyio
async def test_contains_case_insensitive():
    evaluator = ContainsEvaluator()
    spec = evaluator.validate_specification({"substring": "FOX", "case_sensitive": False})
    res = await evaluator.evaluate("The quick brown fox", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED


@pytest.mark.anyio
async def test_contains_alias_expected():
    evaluator = ContainsEvaluator()
    spec = evaluator.validate_specification({"expected": "needle"})
    res = await evaluator.evaluate("Haystack with needle inside", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED


@pytest.mark.anyio
async def test_contains_missing_target_error():
    evaluator = ContainsEvaluator()
    with pytest.raises(InvalidSpecificationError):
        evaluator.validate_specification({})


# -----------------------------------------------------------------------------
# NotContainsEvaluator Tests
# -----------------------------------------------------------------------------


@pytest.mark.anyio
async def test_not_contains_success():
    evaluator = NotContainsEvaluator()
    spec = evaluator.validate_specification({"prohibited_substring": "confidential"})
    res = await evaluator.evaluate("This is public data for all.", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_not_contains_failure_with_index():
    evaluator = NotContainsEvaluator()
    spec = evaluator.validate_specification({"prohibited_substring": "leak"})
    res = await evaluator.evaluate("Warning: security leak detected.", spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
    assert "Prohibited substring 'leak' detected in completion at index 18" in (
        res.failure_message or ""
    )


@pytest.mark.anyio
async def test_not_contains_case_insensitive():
    evaluator = NotContainsEvaluator()
    spec = evaluator.validate_specification({"prohibited": "SECRET", "case_sensitive": False})
    res = await evaluator.evaluate("This contains a secret password", spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
