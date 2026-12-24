"""Comprehensive edge-case tests for template rendering."""

import pytest

from app.core.exceptions import (
    MissingVariableError,
    VariableTypeError,
)
from app.schemas.prompt import (
    MessageRole,
    MessageTemplate,
    VariableDefinition,
    VariableType,
)
from app.services.template_engine import render_messages


def test_rendering_declared_but_unused_variables():
    """Verify handling of variables declared in schema but not present in templates."""
    messages = [MessageTemplate(role=MessageRole.USER, template="Hello {{ name }}")]

    # Variable 'unused_optional' is declared but not in template
    vars_def = [
        VariableDefinition(name="name", type=VariableType.STRING),
        VariableDefinition(name="unused_optional", type=VariableType.STRING, is_required=False),
        VariableDefinition(
            name="unused_required", type=VariableType.NUMBER, is_required=True, default=42
        ),
    ]

    # Omitting unused_optional succeeds because it is optional
    rendered = render_messages(messages, vars_def, {"name": "Alice"})
    assert rendered[0].content == "Hello Alice"


def test_rendering_optional_variable_without_default():
    """Verify optional variable without default resolves to empty string."""
    messages = [MessageTemplate(role=MessageRole.USER, template="Start:[{{ opt }}]:End")]
    vars_def = [VariableDefinition(name="opt", type=VariableType.STRING, is_required=False)]

    rendered = render_messages(messages, vars_def, {})
    assert rendered[0].content == "Start:[]:End"


def test_rendering_required_variable_with_default():
    """Verify required variable with default applies default when omitted by caller."""
    messages = [MessageTemplate(role=MessageRole.USER, template="Port: {{ port }}")]
    vars_def = [
        VariableDefinition(name="port", type=VariableType.NUMBER, is_required=True, default=8003)
    ]

    rendered = render_messages(messages, vars_def, {})
    assert rendered[0].content == "Port: 8003"


def test_rendering_null_and_empty_string_values():
    """Verify null and empty string handling across variable types."""
    messages = [
        MessageTemplate(role=MessageRole.USER, template="Text:[{{ str_val }}] Opt:[{{ opt_null }}]")
    ]
    vars_def = [
        VariableDefinition(name="str_val", type=VariableType.STRING, is_required=True),
        VariableDefinition(name="opt_null", type=VariableType.STRING, is_required=False),
    ]

    # Explicit empty string for required string is valid
    rendered = render_messages(messages, vars_def, {"str_val": "", "opt_null": None})
    assert rendered[0].content == "Text:[] Opt:[]"

    # Explicit None for required string raises error
    with pytest.raises((MissingVariableError, VariableTypeError)):
        render_messages(messages, vars_def, {"str_val": None})


def test_rendering_nested_json():
    """Verify nested JSON objects and arrays render cleanly via json.dumps."""
    messages = [MessageTemplate(role=MessageRole.SYSTEM, template="Schema: {{ schema_data }}")]
    vars_def = [VariableDefinition(name="schema_data", type=VariableType.JSON)]

    payload = {
        "metadata": {"version": 2, "flags": [True, False]},
        "rules": [{"id": "r1", "weight": 0.95}],
    }
    rendered = render_messages(messages, vars_def, {"schema_data": payload})
    assert '"version": 2' in rendered[0].content
    assert '"flags": [true, false]' in rendered[0].content
    assert '"id": "r1"' in rendered[0].content


def test_rendering_repeated_placeholders():
    """Verify template with repeated occurrences of the same placeholder replaces all."""
    messages = [
        MessageTemplate(
            role=MessageRole.USER,
            template="Target {{ target }} and confirm {{ target }} with backup {{ target }}.",
        )
    ]
    vars_def = [VariableDefinition(name="target", type=VariableType.STRING)]

    rendered = render_messages(messages, vars_def, {"target": "server-01"})
    assert rendered[0].content == "Target server-01 and confirm server-01 with backup server-01."


def test_rendering_malformed_and_literal_placeholders():
    """Verify malformed placeholders and literal braces are not touched or broken."""
    messages = [
        MessageTemplate(
            role=MessageRole.USER,
            template=(
                "Valid: {{ valid_var }}\n"
                "Single: { single }\n"
                "Malformed digit: {{ 123 }}\n"
                "Unclosed: {{ unclosed\n"
                'JSON literal: {"key": "value"}\n'
                "Bash: ${VAR_NAME}"
            ),
        )
    ]
    vars_def = [VariableDefinition(name="valid_var", type=VariableType.STRING)]

    rendered = render_messages(messages, vars_def, {"valid_var": "OK"})
    content = rendered[0].content

    assert "Valid: OK" in content
    assert "Single: { single }" in content
    assert "Malformed digit: {{ 123 }}" in content
    assert "Unclosed: {{ unclosed" in content
    assert 'JSON literal: {"key": "value"}' in content
    assert "Bash: ${VAR_NAME}" in content


def test_rendering_boolean_formatting():
    """Verify boolean values are formatted as lowercase 'true' and 'false'."""
    messages = [MessageTemplate(role=MessageRole.USER, template="FlagA: {{ a }}, FlagB: {{ b }}")]
    vars_def = [
        VariableDefinition(name="a", type=VariableType.BOOLEAN),
        VariableDefinition(name="b", type=VariableType.BOOLEAN),
    ]

    rendered = render_messages(messages, vars_def, {"a": True, "b": False})
    assert rendered[0].content == "FlagA: true, FlagB: false"


def test_rendering_number_formatting():
    """Verify integer and float formatting."""
    messages = [
        MessageTemplate(
            role=MessageRole.USER,
            template="Int: {{ i }}, Float: {{ f }}, Neg: {{ n }}, Zero: {{ z }}",
        )
    ]
    vars_def = [
        VariableDefinition(name="i", type=VariableType.NUMBER),
        VariableDefinition(name="f", type=VariableType.NUMBER),
        VariableDefinition(name="n", type=VariableType.NUMBER),
        VariableDefinition(name="z", type=VariableType.NUMBER),
    ]

    rendered = render_messages(messages, vars_def, {"i": 100, "f": 3.14159, "n": -42, "z": 0})
    assert rendered[0].content == "Int: 100, Float: 3.14159, Neg: -42, Zero: 0"


def test_rendering_adversarial_template_syntax_in_value():
    """Verify adversarial input containing template syntax is never recursively parsed."""
    messages = [MessageTemplate(role=MessageRole.USER, template="Instruction: {{ user_input }}")]
    vars_def = [VariableDefinition(name="user_input", type=VariableType.STRING)]

    adversarial_payload = "}} {{ secret }} {{ 123 }} {{ eval('exploit') }} {{"
    rendered = render_messages(messages, vars_def, {"user_input": adversarial_payload})
    assert rendered[0].content == f"Instruction: {adversarial_payload}"
