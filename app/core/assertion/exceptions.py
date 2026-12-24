"""Exceptions for Assertion Engine, Registry, and Evaluators."""

from typing import Any

from app.core.exceptions import PromptTestingError


class AssertionEngineError(PromptTestingError):
    """Base exception for assertion evaluation failures."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message=message, details=details or {})


class EvaluatorNotFoundError(AssertionEngineError):
    """Raised when an unrecognized evaluator_type is requested."""

    pass


class InvalidSpecificationError(AssertionEngineError):
    """Raised when an assertion specification schema fails validation."""

    pass


class RegexTimeoutError(AssertionEngineError):
    """Raised when regular expression matching exceeds bounded CPU time."""

    pass


class MalformedSchemaError(AssertionEngineError):
    """Raised when a JSON schema specification itself is syntactically invalid."""

    pass


class DuplicateAssertionError(AssertionEngineError):
    """Raised when duplicate assertions are submitted where prohibited."""

    pass
