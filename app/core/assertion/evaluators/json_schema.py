"""JSON Schema assertion evaluator supporting Draft 7 and 2020-12."""

import json
from typing import Any

import jsonschema
from jsonschema import Draft7Validator, Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field

from app.core.assertion.base import AssertionEvaluator
from app.core.assertion.evaluators.json_validity import extract_json_content
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionEvaluationResult, AssertionStatus
from app.core.provider.redaction import redact_payload, redact_text

SUPPORTED_DRAFTS = {
    "draft-07": Draft7Validator,
    "draft7": Draft7Validator,
    "7": Draft7Validator,
    "2020-12": Draft202012Validator,
    "draft2020-12": Draft202012Validator,
}


class JsonSchemaSpecification(BaseModel):
    """Configuration schema for json_schema assertion."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_def: dict[str, Any] = Field(
        ...,
        alias="schema",
        description="JSON Schema dictionary conforming to Draft 7 or Draft 2020-12",
    )
    draft: str = Field(
        default="draft-07",
        description="JSON Schema draft specification ('draft-07' or '2020-12')",
    )
    allow_markdown_fences: bool = Field(
        default=True,
        description="Extract JSON from surrounding markdown fences if present",
    )


class JsonSchemaEvaluator(AssertionEvaluator):
    """Deterministic JSON Schema validation evaluator."""

    @property
    def evaluator_type(self) -> str:
        return "json_schema"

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

            if "schema_def" in cleaned and "schema" not in cleaned:
                cleaned["schema"] = cleaned.pop("schema_def")
            elif "schema" in cleaned and "schema_def" in cleaned:
                cleaned.pop("schema_def")

            validated = JsonSchemaSpecification(**cleaned)

            draft_key = validated.draft.strip().lower()
            if draft_key not in SUPPORTED_DRAFTS:
                raise InvalidSpecificationError(
                    f"Unsupported JSON Schema draft '{validated.draft}'. Supported: 'draft-07', '2020-12'.",
                    details={"draft": validated.draft, "supported": ["draft-07", "2020-12"]},
                )

            validator_cls = SUPPORTED_DRAFTS[draft_key]
            # Verify the schema itself is syntactically valid
            try:
                validator_cls.check_schema(validated.schema_def)
            except jsonschema.exceptions.SchemaError as e:
                raise InvalidSpecificationError(
                    f"Malformed JSON Schema definition: {e.message}",
                    details={"schema_error": e.message, "path": list(e.path)},
                ) from e

            # Return normalized dictionary with 'schema' key
            return validated.model_dump(by_alias=True)
        except InvalidSpecificationError:
            raise
        except Exception as e:
            raise InvalidSpecificationError(
                f"Invalid json_schema specification: {e}",
                details={"errors": str(e)},
            ) from e

    async def evaluate(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionEvaluationResult:
        schema_def = specification.get("schema") or specification.get("schema_def")
        draft = specification.get("draft", "draft-07")
        allow_fences = specification.get("allow_markdown_fences", True)

        safe_schema = redact_payload(schema_def) if isinstance(schema_def, dict) else schema_def
        safe_actual = redact_text((actual_output or "")[:1000])

        draft_key = str(draft).strip().lower()
        if draft_key not in SUPPORTED_DRAFTS:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                expected_value=safe_schema,
                actual_value=safe_actual,
                failure_message=f"Unsupported JSON Schema draft: '{draft}'. Supported drafts: 'draft-07', '2020-12'.",
                evaluator_version=self.evaluator_version,
            )

        validator_cls = SUPPORTED_DRAFTS[draft_key]

        # Check schema validity independently from data validity
        try:
            validator_cls.check_schema(schema_def)
        except jsonschema.exceptions.SchemaError as e:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                expected_value=safe_schema,
                actual_value=safe_actual,
                failure_message=f"Malformed JSON Schema specification: {e.message}",
                evaluator_version=self.evaluator_version,
            )

        # Parse completion JSON
        content_to_parse = extract_json_content(actual_output or "", allow_fences)
        if not content_to_parse:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.FAILED,
                score=0.0,
                expected_value=safe_schema,
                actual_value=safe_actual,
                failure_message="Cannot validate JSON Schema: completion is empty.",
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
                expected_value=safe_schema,
                actual_value=safe_actual,
                failure_message=f"Cannot validate JSON Schema: completion is not valid JSON ({e.msg} at line {e.lineno}, col {e.colno}).",
                evaluator_version=self.evaluator_version,
            )

        # Validate instance against schema
        validator = validator_cls(schema_def)
        errors = list(validator.iter_errors(instance))

        if not errors:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.PASSED,
                score=1.0,
                expected_value=safe_schema,
                actual_value=safe_actual,
                failure_message=None,
                evaluator_version=self.evaluator_version,
            )

        formatted_errors = []
        for err in errors[:5]:  # Capture first 5 errors to prevent bloat
            path_str = ".".join(str(p) for p in err.path) if err.path else "$"
            formatted_errors.append(f"[{path_str}] {err.message}")

        msg = f"JSON Schema validation failed with {len(errors)} error(s): " + "; ".join(
            formatted_errors
        )
        return AssertionEvaluationResult(
            assertion_type=self.evaluator_type,
            assertion_specification=specification,
            status=AssertionStatus.FAILED,
            score=0.0,
            expected_value=safe_schema,
            actual_value=safe_actual,
            failure_message=redact_text(msg),
            evaluator_version=self.evaluator_version,
        )
