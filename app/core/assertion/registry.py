"""Thread-safe registry for assertion evaluators."""

from app.core.assertion.base import AssertionEvaluator
from app.core.assertion.exceptions import EvaluatorNotFoundError


class AssertionRegistry:
    """Registry maintaining active assertion evaluator instances."""

    def __init__(self) -> None:
        self._evaluators: dict[str, AssertionEvaluator] = {}

    def register(self, evaluator: AssertionEvaluator) -> None:
        """Register an evaluator instance under its evaluator_type."""
        self._evaluators[evaluator.evaluator_type] = evaluator

    def get(self, evaluator_type: str) -> AssertionEvaluator:
        """Retrieve an evaluator by type, raising EvaluatorNotFoundError if missing."""
        if evaluator_type not in self._evaluators:
            raise EvaluatorNotFoundError(
                f"Unknown assertion type '{evaluator_type}'. Registered types: {list(self._evaluators.keys())}",
                details={
                    "requested_type": evaluator_type,
                    "available_types": list(self._evaluators.keys()),
                },
            )
        return self._evaluators[evaluator_type]

    def has(self, evaluator_type: str) -> bool:
        """Check if an evaluator type is registered."""
        return evaluator_type in self._evaluators

    def list_registered_types(self) -> list[str]:
        """List all currently registered evaluator types."""
        return list(self._evaluators.keys())
