"""Common API schemas and RFC 7807 Problem Detail response models."""

from typing import Any

from pydantic import BaseModel, Field


class ProblemDetails(BaseModel):
    """RFC 7807 compatible problem details envelope."""

    error_code: str = Field(..., description="Machine-readable error classification code")
    message: str = Field(..., description="Human-readable explanation of the error")
    details: dict[str, Any] = Field(default_factory=dict, description="Contextual error details")
    remediation: str | None = Field(None, description="Suggested action to resolve the error")
    correlation_id: str | None = Field(
        None, description="Distributed correlation tracking identifier"
    )
