"""Exact Match assertion evaluator."""

import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.assertion.base import AssertionEvaluator
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionEvaluationResult, AssertionStatus
from app.core.provider.redaction import redact_text


class ExactMatchSpecification(BaseModel):
    """Configuration schema for exact match assertion."""

    model_config = ConfigDict(extra="forbid")

    expected: str = Field(..., description="Target string that output must match exactly")
    case_sensitive: bool = Field(default=True, description="Enforce case-sensitive comparison")
    strip_whitespace: bool = Field(
        default=False, description="Strip leading and trailing whitespace before comparison"
    )
    collapse_whitespace: bool = Field(
        default=False, description="Collapse consecutive whitespace characters into a single space"
    )
    unicode_normalize: str | None = Field(
        default=None,
        description="Optional Unicode normalization form: NFC, NFD, NFKC, or NFKD. None means no normalization.",
    )


class ExactMatchEvaluator(AssertionEvaluator):
    """Deterministic exact match string evaluator."""

    @property
    def evaluator_type(self) -> str:
        return "exact_match"

    @property
    def is_deterministic(self) -> bool:
        return True

    @property
    def evaluator_version(self) -> str:
        return "1.0.0"

    def validate_specification(self, spec_dict: dict[str, Any]) -> dict[str, Any]:
        valid_norms = {"NFC", "NFD", "NFKC", "NFKD", None}
        norm = spec_dict.get("unicode_normalize")
        if norm is not None and norm.upper() not in valid_norms:
            raise InvalidSpecificationError(
                f"Invalid unicode_normalize '{norm}'. Supported: NFC, NFD, NFKC, NFKD.",
                details={"provided": norm},
            )
        try:
            cleaned = spec_dict.copy()
            cleaned.pop("assertion_type", None)
            cleaned.pop("name", None)
            cleaned.pop("depends_on", None)
            cleaned.pop("weight", None)
            validated = ExactMatchSpecification(**cleaned)
            return validated.model_dump()
        except Exception as e:
            raise InvalidSpecificationError(
                f"Invalid exact_match specification: {e}",
                details={"errors": str(e)},
            ) from e

    async def evaluate(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionEvaluationResult:
        spec = ExactMatchSpecification(**specification)

        expected = spec.expected
        actual = actual_output if actual_output is not None else ""

        # Unicode normalization if explicitly configured
        if spec.unicode_normalize:
            norm_form = spec.unicode_normalize.upper()
            expected = unicodedata.normalize(norm_form, expected)
            actual = unicodedata.normalize(norm_form, actual)

        # Whitespace handling
        if spec.strip_whitespace:
            expected = expected.strip()
            actual = actual.strip()

        if spec.collapse_whitespace:
            expected = " ".join(expected.split())
            actual = " ".join(actual.split())

        # Case sensitivity
        comp_expected = expected if spec.case_sensitive else expected.lower()
        comp_actual = actual if spec.case_sensitive else actual.lower()

        is_match = comp_expected == comp_actual

        safe_expected = redact_text(spec.expected[:1000])
        safe_actual = redact_text(actual[:1000])

        if is_match:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.PASSED,
                score=1.0,
                expected_value=safe_expected,
                actual_value=safe_actual,
                failure_message=None,
                evaluator_version=self.evaluator_version,
            )

        # Generate helpful diff diagnostics
        min_len = min(len(comp_expected), len(comp_actual))
        diff_idx = min_len
        for idx in range(min_len):
            if comp_expected[idx] != comp_actual[idx]:
                diff_idx = idx
                break

        msg = (
            f"Expected exact match, but strings differ at index {diff_idx}. "
            f"Expected length={len(comp_expected)}, actual length={len(comp_actual)}."
        )

        return AssertionEvaluationResult(
            assertion_type=self.evaluator_type,
            assertion_specification=specification,
            status=AssertionStatus.FAILED,
            score=0.0,
            expected_value=safe_expected,
            actual_value=safe_actual,
            failure_message=redact_text(msg),
            evaluator_version=self.evaluator_version,
        )
