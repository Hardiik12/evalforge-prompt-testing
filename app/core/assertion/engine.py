"""Assertion Engine orchestrating validation, dispatch, duration tracking, and normalization."""

import time
from typing import Any

from app.core.assertion.evaluators import (
    ContainsEvaluator,
    ExactMatchEvaluator,
    JsonSchemaEvaluator,
    JsonValidityEvaluator,
    NotContainsEvaluator,
    NumericToleranceEvaluator,
    RegexEvaluator,
    RequiredKeysEvaluator,
)
from app.core.assertion.exceptions import (
    EvaluatorNotFoundError,
    InvalidSpecificationError,
)
from app.core.assertion.registry import AssertionRegistry
from app.core.assertion.types import (
    AssertionContext,
    AssertionEvaluationResult,
    AssertionStatus,
)
from app.core.provider.redaction import redact_text, sanitize_for_persistence


class AssertionEngine:
    """Orchestrates deterministic assertion evaluation across model completions."""

    def __init__(self, registry: AssertionRegistry | None = None) -> None:
        self.registry = registry or self._create_default_registry()

    @staticmethod
    def _create_default_registry() -> AssertionRegistry:
        reg = AssertionRegistry()
        reg.register(ExactMatchEvaluator())
        reg.register(ContainsEvaluator())
        reg.register(NotContainsEvaluator())
        reg.register(RegexEvaluator())
        reg.register(JsonValidityEvaluator())
        reg.register(JsonSchemaEvaluator())
        reg.register(RequiredKeysEvaluator())
        reg.register(NumericToleranceEvaluator())
        return reg

    async def evaluate_single(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext | None = None,
    ) -> AssertionEvaluationResult:
        """Evaluate a single assertion specification against model output with isolated exception handling."""
        ctx = context or AssertionContext()
        start_time = time.perf_counter()

        assertion_type = specification.get("assertion_type", "unknown")
        assertion_name = specification.get("name")

        # 1. Resolve Evaluator
        try:
            evaluator = self.registry.get(assertion_type)
        except EvaluatorNotFoundError as e:
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            return AssertionEvaluationResult(
                assertion_type=assertion_type,
                assertion_name=assertion_name,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                failure_message=str(e),
                execution_duration_ms=duration_ms,
                evaluator_version="unknown",
            )

        # 2. Validate Specification
        try:
            validated_spec = evaluator.validate_specification(specification)
        except InvalidSpecificationError as e:
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            return AssertionEvaluationResult(
                assertion_type=assertion_type,
                assertion_name=assertion_name,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                failure_message=f"Invalid specification: {e.message}",
                execution_duration_ms=duration_ms,
                evaluator_version=evaluator.evaluator_version,
            )
        except Exception as e:
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            return AssertionEvaluationResult(
                assertion_type=assertion_type,
                assertion_name=assertion_name,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                failure_message=f"Specification validation error: {str(e)}",
                execution_duration_ms=duration_ms,
                evaluator_version=evaluator.evaluator_version,
            )

        # 3. Execute Evaluator
        try:
            result = await evaluator.evaluate(
                actual_output=actual_output,
                specification=validated_spec,
                context=ctx,
            )
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            result.execution_duration_ms = duration_ms
            result.assertion_name = assertion_name

            # Secret sanitization on outcomes
            if result.failure_message:
                result.failure_message = redact_text(result.failure_message)
            if isinstance(result.expected_value, str):
                result.expected_value = redact_text(result.expected_value)
            elif isinstance(result.expected_value, (dict, list)):
                result.expected_value = sanitize_for_persistence(result.expected_value)

            if isinstance(result.actual_value, str):
                result.actual_value = redact_text(result.actual_value)
            elif isinstance(result.actual_value, (dict, list)):
                result.actual_value = sanitize_for_persistence(result.actual_value)

            return result

        except Exception as e:
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            return AssertionEvaluationResult(
                assertion_type=assertion_type,
                assertion_name=assertion_name,
                assertion_specification=specification,
                status=AssertionStatus.ERROR,
                score=0.0,
                failure_message=f"Unhandled evaluator exception: {type(e).__name__}: {str(e)}",
                execution_duration_ms=duration_ms,
                evaluator_version=evaluator.evaluator_version,
            )

    async def evaluate_suite(
        self,
        actual_output: str,
        specifications: list[dict[str, Any]],
        context: AssertionContext | None = None,
        stop_on_error: bool = False,
    ) -> list[AssertionEvaluationResult]:
        """Evaluate a sequence of assertions, handling dependencies, isolation, and optional early stopping."""
        ctx = context or AssertionContext()
        results: list[AssertionEvaluationResult] = []
        name_to_status: dict[str, AssertionStatus] = {}
        stop_triggered = False

        for spec in specifications:
            assertion_type = spec.get("assertion_type", "unknown")
            assertion_name = spec.get("name")
            depends_on = spec.get("depends_on")

            # Check if execution was halted due to earlier evaluator ERROR
            if stop_triggered:
                results.append(
                    AssertionEvaluationResult(
                        assertion_type=assertion_type,
                        assertion_name=assertion_name,
                        assertion_specification=spec,
                        status=AssertionStatus.SKIPPED,
                        score=0.0,
                        failure_message="Skipped: preceding assertion produced an unhandled error and stop_on_error is enabled.",
                        execution_duration_ms=0,
                    )
                )
                continue

            # Check dependency resolution
            if depends_on and depends_on in name_to_status:
                parent_status = name_to_status[depends_on]
                if parent_status != AssertionStatus.PASSED:
                    results.append(
                        AssertionEvaluationResult(
                            assertion_type=assertion_type,
                            assertion_name=assertion_name,
                            assertion_specification=spec,
                            status=AssertionStatus.SKIPPED,
                            score=0.0,
                            failure_message=f"Skipped: parent assertion '{depends_on}' did not pass (status: {parent_status}).",
                            execution_duration_ms=0,
                        )
                    )
                    if assertion_name:
                        name_to_status[assertion_name] = AssertionStatus.SKIPPED
                    continue

            # Evaluate independently
            eval_res = await self.evaluate_single(
                actual_output=actual_output,
                specification=spec,
                context=ctx,
            )
            results.append(eval_res)

            if assertion_name:
                name_to_status[assertion_name] = eval_res.status

            if stop_on_error and eval_res.status == AssertionStatus.ERROR:
                stop_triggered = True

        return results
