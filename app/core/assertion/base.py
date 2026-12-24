"""Abstract base class for all assertion evaluators."""

from abc import ABC, abstractmethod
from typing import Any

from app.core.assertion.types import AssertionContext, AssertionEvaluationResult


class AssertionEvaluator(ABC):
    """Abstract evaluator protocol for evaluating model completions against expectations."""

    @property
    @abstractmethod
    def evaluator_type(self) -> str:
        """Canonical identifier (e.g. 'exact_match', 'json_schema')."""
        pass

    @property
    @abstractmethod
    def is_deterministic(self) -> bool:
        """True if the evaluator is local, deterministic, and incurs zero token cost."""
        pass

    @property
    def evaluator_version(self) -> str:
        """Version string of the evaluator implementation."""
        return "1.0.0"

    @abstractmethod
    def validate_specification(self, spec_dict: dict[str, Any]) -> dict[str, Any]:
        """Validate and sanitize specification parameters, raising InvalidSpecificationError on failure."""
        pass

    @abstractmethod
    async def evaluate(
        self,
        actual_output: str,
        specification: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionEvaluationResult:
        """Evaluate the actual output against the validated specification and context."""
        pass
