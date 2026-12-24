"""JSON validity assertion evaluator."""

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.assertion.base import AssertionEvaluator
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionEvaluationResult, AssertionStatus
from app.core.provider.redaction import redact_text


class JsonValiditySpecification(BaseModel):
    """Configuration schema for json_validity assertion."""

    model_config = ConfigDict(extra="forbid")

    allow_markdown_fences: bool = Field(
        default=True,
        description="Extract JSON from surrounding ```json ... ``` or ``` ... ``` markdown fences if present",
    )
    expected_type: str | None = Field(
        default=None,
        description="Optional constraint on parsed root type: 'object', 'array', or None for any valid JSON",
    )


def extract_json_content(raw_text: str, allow_markdown_fences: bool) -> str:
    """Extract JSON content from text, handling markdown fences if configured without stripping arbitrary content."""
    text = raw_text.strip()
    if allow_markdown_fences:
        if text.startswith("```json") and text.endswith("```"):
            return text[len("```json") : -3].strip()
        if text.startswith("```JSON") and text.endswith("```"):
            return text[len("```JSON") : -3].strip()
        if text.startswith("```") and text.endswith("```"):
            return text[3:-3].strip()
    return text


class JsonValidityEvaluator(AssertionEvaluator):
    """Deterministic JSON syntax validity evaluator."""

    @property
    def evaluator_type(self) -> str:
        return "json_validity"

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
            validated = JsonValiditySpecification(**cleaned)

            if validated.expected_type is not None and validated.expected_type not in {
                "object",
                "array",
            }:
                raise InvalidSpecificationError(
                    f"Invalid expected_type '{validated.expected_type}'. Supported: 'object', 'array', None.",
                    details={"expected_type": validated.expected_type},
                )
            return validated.model_dump()
        except InvalidSpecificationError:
            raise
        except Exception as e:
            raise InvalidSpecificationError(
                f"Invalid json_validity specification: {e}",
                details={"errors": str(e)},
            ) from e

    async def evaluate(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionEvaluationResult:
        spec = JsonValiditySpecification(**specification)
        raw_output = actual_output if actual_output is not None else ""
        content_to_parse = extract_json_content(raw_output, spec.allow_markdown_fences)

        safe_actual = redact_text(raw_output[:1000])

        if not content_to_parse:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value="valid_json",
                actual_value=safe_actual,
                failure_message="Empty completion is not valid JSON.",
                evaluator_version=self.evaluator_version,
            )

        try:
            parsed = json.loads(content_to_parse)
        except json.JSONDecodeError as e:
            msg = f"Invalid JSON syntax at line {e.lineno}, col {e.colno}: {e.msg}"
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value="valid_json",
                actual_value=safe_actual,
                failure_message=redact_text(msg),
                evaluator_version=self.evaluator_version,
            )

        if spec.expected_type == "object" and not isinstance(parsed, dict):
            msg = f"Expected JSON object at root, but received {type(parsed).__name__}."
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value="json_object",
                actual_value=safe_actual,
                failure_message=msg,
                evaluator_version=self.evaluator_version,
            )

        if spec.expected_type == "array" and not isinstance(parsed, list):
            msg = f"Expected JSON array at root, but received {type(parsed).__name__}."
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value="json_array",
                actual_value=safe_actual,
                failure_message=msg,
                evaluator_version=self.evaluator_version,
            )

        return AssertionEvaluationResult(
            assertion_type=self.evaluator_type,
            assertion_specification=specification,
            status=AssertionStatus.PASSED,
            score=1.0,
            expected_value=spec.expected_type or "valid_json",
            actual_value=safe_actual,
            failure_message=None,
            evaluator_version=self.evaluator_version,
        )
