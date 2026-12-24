"""Pydantic schemas and types for the Assertion Engine and Evaluator suite."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AssertionStatus(StrEnum):
    """Execution status for an individual assertion evaluation."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


class AssertionType(StrEnum):
    """Canonical identifier for built-in deterministic assertion evaluators."""

    EXACT_MATCH = "exact_match"
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    REGEX = "regex"
    JSON_VALIDITY = "json_validity"
    JSON_SCHEMA = "json_schema"
    REQUIRED_KEYS = "required_keys"
    NUMERIC_TOLERANCE = "numeric_tolerance"


class AssertionContext(BaseModel):
    """Contextual metadata provided to evaluators during execution."""

    model_config = ConfigDict(extra="forbid")

    case_id: str | None = None
    case_name: str | None = None
    input_variables: dict[str, Any] = Field(default_factory=dict)
    expected_outcomes: dict[str, Any] = Field(default_factory=dict)
    provider: str | None = None
    model: str | None = None
    rendered_messages: list[dict[str, str]] = Field(default_factory=list)


class BaseAssertionSpecification(BaseModel):
    """Base declarative specification for an assertion."""

    model_config = ConfigDict(extra="forbid")

    assertion_type: str = Field(..., description="Canonical evaluator identifier")
    name: str | None = Field(default=None, description="Optional human-readable label")
    depends_on: str | None = Field(
        default=None, description="Optional parent assertion name that must pass"
    )
    weight: float = Field(default=1.0, ge=0.0, description="Optional weighting factor")


class AssertionEvaluationResult(BaseModel):
    """Normalized outcome returned from evaluating an individual assertion."""

    model_config = ConfigDict(extra="forbid")

    assertion_type: str
    assertion_name: str | None = None
    assertion_specification: dict[str, Any] = Field(default_factory=dict)
    status: AssertionStatus
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    expected_value: Any | None = None
    actual_value: Any | None = None
    failure_message: str | None = None
    execution_duration_ms: int = Field(default=0, ge=0)
    evaluator_version: str = "1.0.0"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def is_success(self) -> bool:
        return self.status == AssertionStatus.PASSED

    @property
    def is_error(self) -> bool:
        return self.status == AssertionStatus.ERROR
