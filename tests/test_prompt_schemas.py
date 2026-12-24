"""Unit tests for Pydantic v2 schemas and data validation."""

import pytest
from pydantic import ValidationError

from app.schemas.prompt import (
    MessageRole,
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)


def test_message_role_validation():
    """Verify accepted and rejected message roles."""
    # Valid roles
    for role in ["system", "developer", "user", "assistant"]:
        msg = MessageTemplate(role=MessageRole(role), template="Sample template")
        assert msg.role == role

    # Invalid role
    with pytest.raises(ValidationError):
        MessageTemplate(role="invalid_role", template="Sample template")  # type: ignore


def test_variable_definition_validations():
    """Verify variable naming, type matching, and default value type checks."""
    # Valid variable
    v = VariableDefinition(name="query_text", type=VariableType.STRING, is_required=True)
    assert v.name == "query_text"
    assert v.type == VariableType.STRING

    # Invalid identifier name
    with pytest.raises(ValidationError) as exc_info:
        VariableDefinition(name="123invalid", type=VariableType.STRING)
    assert "must be a valid identifier" in str(exc_info.value)

    # Invalid default value for string (e.g. passing number)
    with pytest.raises(ValidationError) as exc_info:
        VariableDefinition(name="text_var", type=VariableType.STRING, default=123)
    assert "must be a string" in str(exc_info.value)

    # Invalid default value for number (e.g. passing string or bool)
    with pytest.raises(ValidationError) as exc_info:
        VariableDefinition(name="num_var", type=VariableType.NUMBER, default="not_a_number")
    assert "must be a number" in str(exc_info.value)

    with pytest.raises(ValidationError) as exc_info:
        VariableDefinition(name="num_var", type=VariableType.NUMBER, default=True)
    assert "must be a number" in str(exc_info.value)

    # Invalid default value for boolean (e.g. string "true")
    with pytest.raises(ValidationError) as exc_info:
        VariableDefinition(name="flag_var", type=VariableType.BOOLEAN, default="true")
    assert "must be a boolean" in str(exc_info.value)

    # Valid JSON default
    v_json = VariableDefinition(name="json_var", type=VariableType.JSON, default={"key": "val"})
    assert v_json.default == {"key": "val"}


def test_prompt_family_create_slug_validation():
    """Verify slug formatting and normalization."""
    # Valid lowercase slug
    p = PromptFamilyCreate(slug="intent-classifier-v1", name="Intent Classifier")
    assert p.slug == "intent-classifier-v1"

    # Normalized uppercase to lowercase
    p2 = PromptFamilyCreate(slug="INTENT-CLASSIFIER", name="Intent Classifier")
    assert p2.slug == "intent-classifier"

    # Invalid characters in slug
    with pytest.raises(ValidationError):
        PromptFamilyCreate(slug="invalid slug with spaces", name="Intent Classifier")


def test_prompt_version_create_duplicate_variables():
    """Verify rejection of duplicate variable definitions in PromptVersionCreate."""
    with pytest.raises(ValidationError) as exc_info:
        PromptVersionCreate(
            version_number="1.0.0",
            messages=[MessageTemplate(role=MessageRole.USER, template="{{ var_a }}")],
            variable_definitions=[
                VariableDefinition(name="var_a", type=VariableType.STRING),
                VariableDefinition(name="var_a", type=VariableType.STRING),
            ],
        )
    assert "duplicate names" in str(exc_info.value)
