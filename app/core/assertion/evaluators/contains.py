"""Contains assertion evaluator."""

import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.assertion.base import AssertionEvaluator
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionEvaluationResult, AssertionStatus
from app.core.provider.redaction import redact_text


class ContainsSpecification(BaseModel):
    """Configuration schema for contains assertion."""

    model_config = ConfigDict(extra="forbid")

    substring: str | None = Field(default=None, description="Substring expected in output")
    expected: str | None = Field(default=None, description="Alias for substring")
    case_sensitive: bool = Field(default=True, description="Enforce case-sensitive search")
    unicode_normalize: str | None = Field(
        default=None,
        description="Optional Unicode normalization form: NFC, NFD, NFKC, or NFKD.",
    )

    @model_validator(mode="after")
    def validate_target(self) -> "ContainsSpecification":
        target = self.substring or self.expected
        if target is None:
            raise ValueError("Either 'substring' or 'expected' must be specified.")
        self.substring = target
        return self


class ContainsEvaluator(AssertionEvaluator):
    """Deterministic substring inclusion evaluator."""

    @property
    def evaluator_type(self) -> str:
        return "contains"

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
            validated = ContainsSpecification(**cleaned)
            return validated.model_dump()
        except Exception as e:
            raise InvalidSpecificationError(
                f"Invalid contains specification: {e}",
                details={"errors": str(e)},
            ) from e

    async def evaluate(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionEvaluationResult:
        spec = ContainsSpecification(**specification)
        target = spec.substring or ""
        actual = actual_output if actual_output is not None else ""

        if spec.unicode_normalize:
            norm_form = spec.unicode_normalize.upper()
            target = unicodedata.normalize(norm_form, target)
            actual = unicodedata.normalize(norm_form, actual)

        comp_target = target if spec.case_sensitive else target.lower()
        comp_actual = actual if spec.case_sensitive else actual.lower()

        found = comp_target in comp_actual

        safe_expected = redact_text(target[:1000])
        safe_actual = redact_text(actual[:1000])

        if found:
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

        msg = f"Expected substring '{safe_expected}' was not found in completion."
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
