"""Domain-specific exceptions for prompt management, rendering, and lifecycle."""


class PromptTestingError(Exception):
    """Base domain error for evalforge-prompt-testing."""

    def __init__(self, message: str, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class PromptFamilyNotFoundError(PromptTestingError):
    """Raised when a prompt family is not found."""


class PromptVersionNotFoundError(PromptTestingError):
    """Raised when a specific prompt version is not found."""


class PromptSlugAlreadyExistsError(PromptTestingError):
    """Raised when a prompt family slug already exists."""


class PromptVersionAlreadyExistsError(PromptTestingError):
    """Raised when a prompt family version number already exists."""


class PromptImmutabilityViolationError(PromptTestingError):
    """Raised when an attempt is made to update or delete a PUBLISHED prompt version."""


class TemplateRenderError(PromptTestingError):
    """Base error for template rendering failures."""


class UndeclaredVariableError(TemplateRenderError):
    """Raised when a template contains placeholders not declared in the variable schema."""


class MissingVariableError(TemplateRenderError):
    """Raised when a required variable has no value or default provided."""


class VariableTypeError(TemplateRenderError):
    """Raised when a provided variable value does not conform to the declared type."""


class InvalidMessageRoleError(PromptTestingError):
    """Raised when an unsupported role is specified in a prompt message template."""


class TestCaseNotFoundError(PromptTestingError):
    """Raised when a test case is not found."""

    __test__ = False


class TestSuiteNotFoundError(PromptTestingError):
    """Raised when a test suite is not found."""

    __test__ = False


class SuiteSnapshotNotFoundError(PromptTestingError):
    """Raised when a suite snapshot is not found."""


class DuplicateSuiteMembershipError(PromptTestingError):
    """Raised when a test case is added to a suite it already belongs to."""


class EmptySuiteSnapshotError(PromptTestingError):
    """Raised when attempting to create a snapshot from an empty suite."""


class TestCaseValidationError(PromptTestingError):
    """Raised when test case input or expected outcomes fail validation."""

    __test__ = False


class SecretDetectedError(PromptTestingError):
    """Raised when potential secrets or credentials are found in test inputs."""


class SuiteImmutabilityViolationError(PromptTestingError):
    """Raised when an attempt is made to update or delete an immutable suite snapshot."""


class PromptCompatibilityError(PromptTestingError):
    """Raised when test case inputs do not satisfy a prompt version's variable contract."""


class DatasetImportError(PromptTestingError):
    """Raised when importing a dataset payload fails validation."""


class ExecutionRunNotFoundError(PromptTestingError):
    """Raised when an execution run is not found."""


class ExecutionCaseResultNotFoundError(PromptTestingError):
    """Raised when an execution case result is not found."""


class InvalidStateTransitionError(PromptTestingError):
    """Raised when attempting an illegal execution lifecycle transition."""


class ExecutionImmutabilityViolationError(PromptTestingError):
    """Raised when attempting to modify a terminal or frozen execution entity."""


class PromptNotExecutableError(PromptTestingError):
    """Raised when attempting to execute against an unexecutable prompt version."""


class SnapshotNotExecutableError(PromptTestingError):
    """Raised when attempting to execute against an invalid or unexecutable snapshot."""


class BudgetExceededError(PromptTestingError):
    """Raised when budget reservation exceeds the allocated execution maximum."""


class ExecutionVerificationError(PromptTestingError):
    """Raised when execution identity or configuration verification fails."""


class IdempotencyPayloadConflictError(PromptTestingError):
    """Raised when an execution creation request uses an existing idempotency key with conflicting payload parameters."""
