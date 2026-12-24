"""Numeric tolerance assertion evaluator supporting absolute and relative comparisons."""

import json
import math
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.assertion.base import AssertionEvaluator
from app.core.assertion.evaluators.json_validity import extract_json_content
from app.core.assertion.evaluators.required_keys import resolve_nested_path
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionEvaluationResult, AssertionStatus
from app.core.provider.redaction import redact_text


class NumericToleranceSpecification(BaseModel):
    """Configuration schema for numeric_tolerance assertion."""

    model_config = ConfigDict(extra="forbid")

    expected: float = Field(..., description="Target numeric value")
    tolerance: float = Field(
        default=0.0,
        ge=0.0,
        description="Non-negative tolerance threshold (absolute or relative fraction)",
    )
    relative: bool = Field(
        default=False,
        description="If True, test |actual - expected| / |expected| <= tolerance. If False, test |actual - expected| <= tolerance.",
    )
    json_path: str | None = Field(
        default=None,
        description="Optional dot-separated path to extract numeric value from JSON response",
    )
    allow_markdown_fences: bool = Field(
        default=True,
        description="Extract JSON from surrounding markdown fences if json_path is specified",
    )


class NumericToleranceEvaluator(AssertionEvaluator):
    """Deterministic numeric equality evaluator with absolute/relative tolerance."""

    @property
    def evaluator_type(self) -> str:
        return "numeric_tolerance"

    @property
    def is_deterministic(self) -> bool:
        return True

    @property
    def evaluator_version(self) -> str:
        return "1.0.0"

    def validate_specification(self, spec_dict: dict[str, Any]) -> dict[str, Any]:
        try:
            cleaned = spec_dict.copy()
            cleaned.pop("assertion_type", None)
            cleaned.pop("name", None)
            cleaned.pop("depends_on", None)
            cleaned.pop("weight", None)
            validated = NumericToleranceSpecification(**cleaned)

            if validated.tolerance < 0.0:
                raise InvalidSpecificationError(
                    f"Tolerance must be non-negative, received {validated.tolerance}",
                    details={"tolerance": validated.tolerance},
                )

            if validated.relative and validated.expected == 0.0:
                raise InvalidSpecificationError(
                    "Relative tolerance is undefined when expected value is 0.0 (division by zero). Use absolute tolerance instead.",
                    details={"expected": validated.expected, "relative": validated.relative},
                )

            return validated.model_dump()
        except InvalidSpecificationError:
            raise
        except Exception as e:
            raise InvalidSpecificationError(
                f"Invalid numeric_tolerance specification: {e}",
                details={"errors": str(e)},
            ) from e

    def _extract_numeric_value(
        self, raw_text: str, json_path: str | None, allow_fences: bool
    ) -> tuple[bool, float | None, str | None]:
        """Extract numeric value from plain text or JSON path. Returns (success, value, error_msg)."""
        if json_path is not None:
            content = extract_json_content(raw_text, allow_fences)
            try:
                data = json.loads(content)
            except Exception as e:
                return (
                    False,
                    None,
                    f"Cannot extract numeric value at '{json_path}': invalid JSON ({str(e)})",
                )

            exists, val = resolve_nested_path(data, json_path)
            if not exists:
                return False, None, f"JSON path '{json_path}' does not exist in completion"

            if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
                return (
                    False,
                    None,
                    f"Value at JSON path '{json_path}' is {type(val).__name__}, not a number",
                )

            return True, float(val), None

        # Direct text parsing
        cleaned_text = raw_text.strip()
        if not cleaned_text:
            return False, None, "Completion text is empty, cannot parse number"

        try:
            val = float(cleaned_text)
            if math.isnan(val) or math.isinf(val):
                return False, None, f"Parsed numeric value is invalid: {val}"
            return True, val, None
        except ValueError:
            return False, None, f"Completion '{cleaned_text[:50]}' cannot be parsed as a number"

    async def evaluate(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionEvaluationResult:
        spec = NumericToleranceSpecification(**specification)
        raw_text = actual_output if actual_output is not None else ""

        safe_expected = {
            "expected": spec.expected,
            "tolerance": spec.tolerance,
            "relative": spec.relative,
            "json_path": spec.json_path,
        }
        safe_actual = redact_text(raw_text[:1000])

        # Validate configuration safety at runtime
        if spec.relative and spec.expected == 0.0:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                expected_value=safe_expected,
                actual_value=safe_actual,
                failure_message="Relative tolerance is undefined when expected value is 0.0.",
                evaluator_version=self.evaluator_version,
            )

        if spec.tolerance < 0.0:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                expected_value=safe_expected,
                actual_value=safe_actual,
                failure_message=f"Invalid negative tolerance: {spec.tolerance}",
                evaluator_version=self.evaluator_version,
            )

        success, actual_num, err_msg = self._extract_numeric_value(
            raw_text, spec.json_path, spec.allow_markdown_fences
        )

        if not success:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value=safe_expected,
                actual_value=safe_actual,
                failure_message=err_msg,
                evaluator_version=self.evaluator_version,
            )

        assert actual_num is not None

        # Perform numerical comparison
        abs_diff = abs(actual_num - spec.expected)

        # Boundary inclusive comparison with small epsilon for IEEE 754 precision
        epsilon = 1e-12

        if spec.relative:
            rel_diff = abs_diff / abs(spec.expected)
            is_within = rel_diff <= (spec.tolerance + epsilon)
            diff_metric = rel_diff
            metric_label = "relative_diff"
        else:
            is_within = abs_diff <= (spec.tolerance + epsilon)
            diff_metric = abs_diff
            metric_label = "absolute_diff"

        if is_within:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.PASSED,
                score=1.0,
                expected_value=safe_expected,
                actual_value=actual_num,
                failure_message=None,
                evaluator_version=self.evaluator_version,
            )

        msg = (
            f"Value {actual_num} outside acceptable tolerance. "
            f"Expected {spec.expected} (tolerance={spec.tolerance}, relative={spec.relative}), "
            f"measured {metric_label}={diff_metric:.6g}."
        )

        return AssertionEvaluationResult(
            assertion_type=self.evaluator_type,
            assertion_specification=specification,
            status=AssertionStatus.FAILED,
            score=0.0,
            expected_value=safe_expected,
            actual_value=actual_num,
            failure_message=msg,
            evaluator_version=self.evaluator_version,
        )
