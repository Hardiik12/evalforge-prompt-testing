"""Regex assertion evaluator with ReDoS protection and bounded C-level execution timeout."""

from typing import Any

import regex
from pydantic import BaseModel, ConfigDict, Field

from app.core.assertion.base import AssertionEvaluator
from app.core.assertion.exceptions import InvalidSpecificationError
from app.core.assertion.types import AssertionContext, AssertionEvaluationResult, AssertionStatus
from app.core.provider.redaction import redact_text

FLAG_MAP = {
    "i": regex.IGNORECASE,
    "ignorecase": regex.IGNORECASE,
    "m": regex.MULTILINE,
    "multiline": regex.MULTILINE,
    "s": regex.DOTALL,
    "dotall": regex.DOTALL,
    "x": regex.VERBOSE,
    "verbose": regex.VERBOSE,
    "a": regex.ASCII,
    "ascii": regex.ASCII,
}


class RegexSpecification(BaseModel):
    """Configuration schema for regex pattern assertion."""

    model_config = ConfigDict(extra="forbid")

    pattern: str = Field(..., description="Regular expression pattern to evaluate")
    flags: list[str] = Field(
        default_factory=list, description="Regex flags (e.g. ['IGNORECASE', 'm'])"
    )
    timeout_ms: int = Field(
        default=50,
        ge=1,
        le=5000,
        description="Maximum execution timeout in milliseconds (ReDoS protection)",
    )
    match_type: str = Field(
        default="search",
        description="Match mode: 'search', 'match', or 'fullmatch'",
    )


class RegexEvaluator(AssertionEvaluator):
    """Deterministic regex evaluator with bounded execution timeout."""

    @property
    def evaluator_type(self) -> str:
        return "regex"

    @property
    def is_deterministic(self) -> bool:
        return True

    @property
    def evaluator_version(self) -> str:
        return "1.0.0"

    def _parse_flags(self, flag_list: list[str]) -> int:
        combined = 0
        for f in flag_list:
            key = f.strip().lower()
            if key in FLAG_MAP:
                combined |= FLAG_MAP[key]
            else:
                raise InvalidSpecificationError(
                    f"Unsupported regex flag '{f}'. Supported flags: {list(FLAG_MAP.keys())}",
                    details={"flag": f},
                )
        return combined

    def validate_specification(self, spec_dict: dict[str, Any]) -> dict[str, Any]:
        try:
            cleaned = spec_dict.copy()
            cleaned.pop("assertion_type", None)
            cleaned.pop("name", None)
            cleaned.pop("depends_on", None)
            cleaned.pop("weight", None)
            validated = RegexSpecification(**cleaned)

            if validated.match_type not in {"search", "match", "fullmatch"}:
                raise InvalidSpecificationError(
                    f"Invalid match_type '{validated.match_type}'. Supported: 'search', 'match', 'fullmatch'.",
                    details={"match_type": validated.match_type},
                )

            compiled_flags = self._parse_flags(validated.flags)
            regex.compile(validated.pattern, flags=compiled_flags)
            return validated.model_dump()
        except InvalidSpecificationError:
            raise
        except regex.error as e:
            raise InvalidSpecificationError(
                f"Malformed regex pattern '{spec_dict.get('pattern')}': {e}",
                details={"pattern": spec_dict.get("pattern"), "error": str(e)},
            ) from e
        except Exception as e:
            raise InvalidSpecificationError(
                f"Invalid regex specification: {e}",
                details={"errors": str(e)},
            ) from e

    async def evaluate(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionEvaluationResult:
        spec = RegexSpecification(**specification)
        actual = actual_output if actual_output is not None else ""
        timeout_sec = spec.timeout_ms / 1000.0

        safe_pattern = redact_text(spec.pattern[:500])
        safe_actual = redact_text(actual[:1000])

        try:
            compiled_flags = self._parse_flags(spec.flags)
            compiled = regex.compile(spec.pattern, flags=compiled_flags)

            if spec.match_type == "fullmatch":
                match_res = regex.fullmatch(compiled, actual, timeout=timeout_sec)
            elif spec.match_type == "match":
                match_res = regex.match(compiled, actual, timeout=timeout_sec)
            else:
                match_res = regex.search(compiled, actual, timeout=timeout_sec)

        except TimeoutError:
            # Genuine ReDoS or timeout -> must return status = ERROR, not FAILED
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                expected_value=safe_pattern,
                actual_value=safe_actual,
                failure_message=(
                    f"Regex execution timed out after {spec.timeout_ms} ms "
                    f"(catastrophic backtracking / ReDoS protection triggered)."
                ),
                evaluator_version=self.evaluator_version,
            )
        except regex.error as e:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                expected_value=safe_pattern,
                actual_value=safe_actual,
                failure_message=f"Regex execution error: {str(e)}",
                evaluator_version=self.evaluator_version,
            )

        if match_res is not None:
            return AssertionEvaluationResult(
                assertion_type=self.evaluator_type,
                assertion_specification=specification,
                status=AssertionStatus.PASSED,
                score=1.0,
                expected_value=safe_pattern,
                actual_value=safe_actual,
                failure_message=None,
                evaluator_version=self.evaluator_version,
            )

        msg = f"Pattern '{safe_pattern}' failed to match completion."
        return AssertionEvaluationResult(
            assertion_type=self.evaluator_type,
            assertion_specification=specification,
            status=AssertionStatus.FAILED,
            score=0.0,
            expected_value=safe_pattern,
            actual_value=safe_actual,
            failure_message=redact_text(msg),
            evaluator_version=self.evaluator_version,
        )
