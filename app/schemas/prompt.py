"""Pydantic schemas for Prompt Families, Prompt Versions, and Template Rendering."""

import re
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator


class MessageRole(StrEnum):
    """Supported LLM message roles."""

    SYSTEM = "system"
    DEVELOPER = "developer"
    USER = "user"
    ASSISTANT = "assistant"


class VariableType(StrEnum):
    """Supported variable data types."""

    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"
    JSON = "json"


class PromptStatus(StrEnum):
    """Prompt version lifecycle status."""

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    DEPRECATED = "DEPRECATED"


IDENTIFIER_REGEX = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


class MessageTemplate(BaseModel):
    """Single message template with role and content template."""

    role: MessageRole = Field(..., description="Message role (system, developer, user, assistant)")
    template: str = Field(
        ..., min_length=1, description="Message template with optional {{ var }} placeholders"
    )


class VariableDefinition(BaseModel):
    """Typed definition of a prompt template variable."""

    name: str = Field(..., description="Variable identifier name (alphanumeric and underscores)")
    type: VariableType = Field(
        ..., description="Expected variable type: string, number, boolean, json"
    )
    is_required: bool = Field(default=True, description="Whether the variable must be provided")
    default: Any | None = Field(default=None, description="Default value if omitted")
    description: str | None = Field(
        default=None, description="Human description of the variable purpose"
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not IDENTIFIER_REGEX.match(v):
            raise ValueError(
                f"Variable name '{v}' must be a valid identifier (alphanumeric and underscores, not starting with digit)."
            )
        return v

    @model_validator(mode="after")
    def validate_default_type(self) -> "VariableDefinition":
        if self.default is not None:
            v_type = self.type
            val = self.default
            if v_type == VariableType.STRING and not isinstance(val, str):
                raise ValueError(
                    f"Default for variable '{self.name}' must be a string, got {type(val).__name__}"
                )
            elif v_type == VariableType.NUMBER:
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    raise ValueError(
                        f"Default for variable '{self.name}' must be a number, got {type(val).__name__}"
                    )
            elif v_type == VariableType.BOOLEAN and not isinstance(val, bool):
                raise ValueError(
                    f"Default for variable '{self.name}' must be a boolean, got {type(val).__name__}"
                )
            elif v_type == VariableType.JSON and not isinstance(val, (dict, list)):
                raise ValueError(
                    f"Default for variable '{self.name}' must be a dict or list (json), got {type(val).__name__}"
                )
        return self


# -------------------------------------------------------------------------
# Prompt Family Schemas
# -------------------------------------------------------------------------


class PromptFamilyCreate(BaseModel):
    """Payload to create a new prompt family."""

    slug: str = Field(..., min_length=1, max_length=128, description="URL-safe unique identifier")
    name: str = Field(
        ..., min_length=1, max_length=255, description="Human-readable prompt family name"
    )
    description: str | None = Field(None, description="Detailed explanation of prompt use case")
    tags: list[str] = Field(default_factory=list, description="Categorization tags")

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not re.match(r"^[a-z0-9_\-]+$", cleaned):
            raise ValueError(
                "Slug must contain only lowercase alphanumeric characters, dashes, and underscores."
            )
        return cleaned


class PromptFamilyUpdate(BaseModel):
    """Payload to update an existing prompt family."""

    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    tags: list[str] | None = None


class PromptFamilyResponse(BaseModel):
    """Response representation of a prompt family."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    slug: str
    name: str
    description: str | None
    tags: list[str]
    latest_version: str | None = None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def prompt_family_id(self) -> str:
        return self.id


# -------------------------------------------------------------------------
# Prompt Version Schemas
# -------------------------------------------------------------------------


class PromptVersionCreate(BaseModel):
    """Payload to create a new draft prompt version."""

    version_number: str = Field(
        ...,
        min_length=1,
        max_length=32,
        description="Semantic or sequential version string (e.g. 1.0.0 or 1)",
    )
    change_summary: str | None = Field(None, description="Summary of changes in this version")
    messages: list[MessageTemplate] = Field(..., min_length=1, description="Message templates")
    variable_definitions: list[VariableDefinition] = Field(
        default_factory=list, description="Typed variable definitions"
    )

    @field_validator("variable_definitions")
    @classmethod
    def validate_unique_variable_names(
        cls, v: list[VariableDefinition]
    ) -> list[VariableDefinition]:
        names = [var.name for var in v]
        if len(names) != len(set(names)):
            raise ValueError("Variable definitions contain duplicate names.")
        return v


class PromptVersionUpdate(BaseModel):
    """Payload to update an existing draft prompt version."""

    change_summary: str | None = None
    messages: list[MessageTemplate] | None = Field(None, min_length=1)
    variable_definitions: list[VariableDefinition] | None = None

    @field_validator("variable_definitions")
    @classmethod
    def validate_unique_variable_names(
        cls, v: list[VariableDefinition] | None
    ) -> list[VariableDefinition] | None:
        if v is not None:
            names = [var.name for var in v]
            if len(names) != len(set(names)):
                raise ValueError("Variable definitions contain duplicate names.")
        return v


class PromptVersionResponse(BaseModel):
    """Response representation of a prompt version."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    prompt_family_id: str
    version_number: str
    status: PromptStatus
    prompt_fingerprint: str
    messages: list[MessageTemplate] = Field(default_factory=list)
    variable_definitions: list[VariableDefinition] = Field(default_factory=list)
    change_summary: str | None = None
    created_at: datetime
    published_at: datetime | None = None

    @computed_field
    @property
    def prompt_version_id(self) -> str:
        return self.id


# -------------------------------------------------------------------------
# Rendering & Validation Schemas
# -------------------------------------------------------------------------


class RenderRequest(BaseModel):
    """Request payload for rendering a prompt version."""

    variables: dict[str, Any] = Field(
        default_factory=dict, description="Key-value mapping of variable inputs"
    )


class RenderedMessage(BaseModel):
    """Individual rendered message with resolved template text."""

    role: MessageRole
    content: str


class RenderResponse(BaseModel):
    """Response containing rendered messages and approximate token estimate.

    DISCLAIMER: The estimated_tokens field is an approximate character-based heuristic
    (~len/4 characters) intended solely for rough prompt template sizing. It is NOT an
    actual model token count, NOT provider-reported token usage, and MUST NOT be used
    as billing evidence.
    """

    rendered_messages: list[RenderedMessage]
    estimated_tokens: int = Field(
        ...,
        description="Approximate character-based heuristic estimate (~len/4). NOT actual model token usage or billing evidence.",
    )
    prompt_fingerprint: str
    token_estimation_method: str = Field(
        default="character_heuristic_approximate",
        description="Designation of estimation method to prevent confusion with exact or provider-reported token usage.",
    )


class VariableValidationRequest(BaseModel):
    """Request payload for validating variables against a prompt version."""

    variables: dict[str, Any] = Field(default_factory=dict)


class VariableValidationResponse(BaseModel):
    """Response summarizing variable validation results."""

    is_valid: bool
    errors: list[str] = Field(default_factory=list)
