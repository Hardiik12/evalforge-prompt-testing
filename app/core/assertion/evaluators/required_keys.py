"""Required keys assertion evaluator with null, empty, and nested path discrimination."""

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.assertion.base import AssertionEvaluator
from app.core.assertion.evaluators.json_validity import extract_json_content
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionEvaluationResult, AssertionStatus
from app.core.provider.redaction import redact_text


class RequiredKeysSpecification(BaseModel):
    """Configuration schema for required_keys assertion."""

    model_config = ConfigDict(extra="forbid")

    keys: list[str] = Field(
        default_factory=list, description="Top-level JSON keys that must be present"
    )
    nested_paths: list[str] = Field(
        default_factory=list,
        description="Dot-separated nested paths (e.g. ['user.profile.id', 'data.items'])",
    )
    allow_null: bool = Field(
        default=True,
        description="If False, keys that are present with a null value are rejected",
    )
    allow_empty: bool = Field(
        default=True,
        description="If False, keys that are present with empty string, empty list, or empty dict are rejected",
    )
    allow_markdown_fences: bool = Field(
        default=True,
        description="Extract JSON from surrounding markdown fences if present",
    )


def resolve_nested_path(data: Any, path: str) -> tuple[bool, Any]:
    """Traverse dot-separated path in nested dictionary/list. Returns (exists, value)."""
    parts = path.split(".")
    current = data
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def is_empty_value(val: Any) -> bool:
    """Check if a value is considered empty (empty string, empty list, or empty dict)."""
    if val == "":
        return True
    if isinstance(val, (list, dict, set, tuple)) and len(val) == 0:
        return True
    return False


class RequiredKeysEvaluator(AssertionEvaluator):
    """Deterministic JSON required keys and paths presence evaluator."""

    @property
    def evaluator_type(self) -> str:
        return "required_keys"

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
            validated = RequiredKeysSpecification(**cleaned)

            if not validated.keys and not validated.nested_paths:
                raise InvalidSpecificationError(
                    "At least one key or nested_path must be configured for required_keys assertion.",
                    details={"keys": validated.keys, "nested_paths": validated.nested_paths},
                )
            return validated.model_dump()
        except InvalidSpecificationError:
            raise
        except Exception as e:
            raise InvalidSpecificationError(
                f"Invalid required_keys specification: {e}",
                details={"errors": str(e)},
            ) from e

    async def evaluate(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionEvaluationResult:
        spec = RequiredKeysSpecification(**specification)
        content_to_parse = extract_json_content(actual_output or "", spec.allow_markdown_fences)

        safe_expected = {
            "keys": spec.keys,
            "nested_paths": spec.nested_paths,
            "allow_null": spec.allow_null,
            "allow_empty": spec.allow_empty,
        }
        safe_actual = redact_text((actual_output or "")[:1000])

        if not content_to_parse:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value=safe_expected,
                actual_value=safe_actual,
                failure_message="Cannot inspect required keys: completion is empty.",
                evaluator_version=self.evaluator_version,
            )

        try:
            instance = json.loads(content_to_parse)
        except json.JSONDecodeError as e:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value=safe_expected,
                actual_value=safe_actual,
                failure_message=f"Invalid JSON syntax ({e.msg} at line {e.lineno}, col {e.colno}): cannot inspect required keys.",
                evaluator_version=self.evaluator_version,
            )

        if not isinstance(instance, dict):
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value=safe_expected,
                actual_value=safe_actual,
                failure_message=f"Expected JSON root to be an object/dict, but received {type(instance).__name__}.",
                evaluator_version=self.evaluator_version,
            )

        missing_keys: list[str] = []
        null_keys: list[str] = []
        empty_keys: list[str] = []

        # Check top-level keys
        for k in spec.keys:
            if k not in instance:
                missing_keys.append(k)
            else:
                val = instance[k]
                if val is None and not spec.allow_null:
                    null_keys.append(k)
                elif is_empty_value(val) and not spec.allow_empty:
                    empty_keys.append(k)

        # Check nested paths
        for path in spec.nested_paths:
            exists, val = resolve_nested_path(instance, path)
            if not exists:
                missing_keys.append(path)
            else:
                if val is None and not spec.allow_null:
                    null_keys.append(path)
                elif is_empty_value(val) and not spec.allow_empty:
                    empty_keys.append(path)

        # Check if all satisfied
        if not missing_keys and not null_keys and not empty_keys:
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

        # Build precise diagnostic message
        diagnostic_parts = []
        if missing_keys:
            diagnostic_parts.append(f"Missing required key(s): {missing_keys}")
        if null_keys:
            diagnostic_parts.append(f"Key(s) present with null value: {null_keys}")
        if empty_keys:
            diagnostic_parts.append(f"Key(s) present with empty value: {empty_keys}")

        return AssertionEvaluationResult(
            assertion_type=self.evaluator_type,
            assertion_specification=specification,
            status=AssertionStatus.FAILED,
            score=0.0,
            expected_value=safe_expected,
            actual_value=safe_actual,
            failure_message="; ".join(diagnostic_parts),
            evaluator_version=self.evaluator_version,
        )
