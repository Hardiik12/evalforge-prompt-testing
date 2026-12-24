"""Tests for Numeric Tolerance assertion evaluator."""

import pytest

from app.core.assertion.evaluators.numeric_tolerance import NumericToleranceEvaluator
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionStatus


@pytest.mark.anyio
async def test_numeric_tolerance_absolute_success():
    evaluator = NumericToleranceEvaluator()
    spec = evaluator.validate_specification({"expected": 100.0, "tolerance": 5.0})
    res = await evaluator.evaluate("103.5", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED
    assert res.score == 1.0


@pytest.mark.anyio
async def test_numeric_tolerance_absolute_failure():
    evaluator = NumericToleranceEvaluator()
    spec = evaluator.validate_specification({"expected": 100.0, "tolerance": 2.0})
    res = await evaluator.evaluate("104.5", spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert res.score == 0.0
    assert "outside acceptable tolerance" in (res.failure_message or "")


@pytest.mark.anyio
async def test_numeric_tolerance_boundary_equality():
    evaluator = NumericToleranceEvaluator()
    spec = evaluator.validate_specification({"expected": 50.0, "tolerance": 1.0})
    # Exactly on boundary: 51.0 (diff == 1.0) -> Passes
    res_high = await evaluator.evaluate("51.0", spec, AssertionContext())
    assert res_high.status == AssertionStatus.PASSED

    # Exactly on boundary: 49.0 (diff == 1.0) -> Passes
    res_low = await evaluator.evaluate("49.0", spec, AssertionContext())
    assert res_low.status == AssertionStatus.PASSED

    # Outside boundary: 51.0001 -> Fails
    res_outside = await evaluator.evaluate("51.0001", spec, AssertionContext())
    assert res_outside.status == AssertionStatus.FAILED


@pytest.mark.anyio
async def test_numeric_tolerance_floating_point_precision():
    evaluator = NumericToleranceEvaluator()
    # 0.1 + 0.2 == 0.30000000000000004 in IEEE 754
    spec = evaluator.validate_specification({"expected": 0.3, "tolerance": 0.0})
    res = await evaluator.evaluate("0.3", spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED


@pytest.mark.anyio
async def test_numeric_tolerance_zeros_and_negatives():
    evaluator = NumericToleranceEvaluator()
    # Zero expected
    spec_zero = evaluator.validate_specification({"expected": 0.0, "tolerance": 0.01})
    res_zero = await evaluator.evaluate("-0.005", spec_zero, AssertionContext())
    assert res_zero.status == AssertionStatus.PASSED

    # Negative values
    spec_neg = evaluator.validate_specification({"expected": -42.0, "tolerance": 1.0})
    res_neg = await evaluator.evaluate("-42.5", spec_neg, AssertionContext())
    assert res_neg.status == AssertionStatus.PASSED

    res_neg_fail = await evaluator.evaluate("-44.0", spec_neg, AssertionContext())
    assert res_neg_fail.status == AssertionStatus.FAILED


@pytest.mark.anyio
async def test_numeric_tolerance_relative():
    evaluator = NumericToleranceEvaluator()
    # 10% relative tolerance around 200 -> [180, 220]
    spec = evaluator.validate_specification(
        {"expected": 200.0, "tolerance": 0.10, "relative": True}
    )
    res_pass = await evaluator.evaluate("215.0", spec, AssertionContext())
    assert res_pass.status == AssertionStatus.PASSED

    res_fail = await evaluator.evaluate("225.0", spec, AssertionContext())
    assert res_fail.status == AssertionStatus.FAILED


@pytest.mark.anyio
async def test_numeric_tolerance_relative_zero_expected_rejected():
    evaluator = NumericToleranceEvaluator()
    with pytest.raises(InvalidSpecificationError) as exc_info:
        evaluator.validate_specification({"expected": 0.0, "tolerance": 0.10, "relative": True})
    assert "Relative tolerance is undefined when expected value is 0.0" in str(exc_info.value)


@pytest.mark.anyio
async def test_numeric_tolerance_negative_tolerance_rejected():
    evaluator = NumericToleranceEvaluator()
    with pytest.raises(InvalidSpecificationError) as exc_info:
        evaluator.validate_specification({"expected": 10.0, "tolerance": -1.0})
    assert "Tolerance must be non-negative" in str(
        exc_info.value
    ) or "greater than or equal to 0" in str(exc_info.value)


@pytest.mark.anyio
async def test_numeric_tolerance_json_path_extraction():
    evaluator = NumericToleranceEvaluator()
    spec = evaluator.validate_specification(
        {
            "expected": 0.95,
            "tolerance": 0.02,
            "json_path": "evaluation.f1_score",
        }
    )
    json_text = '{"model": "evalforge", "evaluation": {"f1_score": 0.962}}'
    res = await evaluator.evaluate(json_text, spec, AssertionContext())
    assert res.status == AssertionStatus.PASSED

    # Missing path fails
    spec_bad_path = evaluator.validate_specification(
        {
            "expected": 0.95,
            "tolerance": 0.02,
            "json_path": "evaluation.precision",
        }
    )
    res_bad_path = await evaluator.evaluate(json_text, spec_bad_path, AssertionContext())
    assert res_bad_path.status == AssertionStatus.FAILED
    assert "JSON path 'evaluation.precision' does not exist" in (res_bad_path.failure_message or "")


@pytest.mark.anyio
async def test_numeric_tolerance_non_numeric_input():
    evaluator = NumericToleranceEvaluator()
    spec = evaluator.validate_specification({"expected": 10.0, "tolerance": 1.0})
    res = await evaluator.evaluate("not a number", spec, AssertionContext())
    assert res.status == AssertionStatus.FAILED
    assert "cannot be parsed as a number" in (res.failure_message or "")
