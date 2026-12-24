"""Safe, declarative prompt template rendering engine with strict type checking."""

import json
import re
from typing import Any

from app.core.exceptions import (
    MissingVariableError,
    TemplateRenderError,
    UndeclaredVariableError,
    VariableTypeError,
)
from app.schemas.prompt import (
    MessageRole,
    MessageTemplate,
    RenderedMessage,
    VariableDefinition,
    VariableType,
)

# Regex matching {{ var_name }} with optional surrounding whitespace
PLACEHOLDER_REGEX = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


def extract_placeholders(template_text: str) -> set[str]:
    """Extract all unique placeholder variable names from a template string."""
    return set(PLACEHOLDER_REGEX.findall(template_text))


def extract_all_placeholders(messages: list[MessageTemplate] | list[dict[str, Any]]) -> set[str]:
    """Extract all unique placeholder names across all message templates."""
    found: set[str] = set()
    for msg in messages:
        text = msg.template if isinstance(msg, MessageTemplate) else msg.get("template", "")
        found.update(extract_placeholders(text))
    return found


def validate_variable_definitions_coverage(
    messages: list[MessageTemplate] | list[dict[str, Any]],
    variable_definitions: list[VariableDefinition] | list[dict[str, Any]],
) -> None:
    """Ensure all placeholders used in messages are declared in variable_definitions."""
    declared_names = {
        vd.name if isinstance(vd, VariableDefinition) else vd["name"] for vd in variable_definitions
    }
    used_placeholders = extract_all_placeholders(messages)
    undeclared = used_placeholders - declared_names
    if undeclared:
        sorted_undeclared = sorted(undeclared)
        raise UndeclaredVariableError(
            f"Prompt template contains undeclared variable placeholder(s): {sorted_undeclared}. "
            f"All placeholders must be declared in variable_definitions.",
            details={"undeclared_variables": sorted_undeclared},
        )


def validate_and_resolve_variables(
    variable_definitions: list[VariableDefinition] | list[dict[str, Any]],
    provided_values: dict[str, Any],
) -> dict[str, Any]:
    """Validate supplied variable values against typed definitions and apply defaults."""
    resolved: dict[str, Any] = {}
    defs = [
        vd if isinstance(vd, VariableDefinition) else VariableDefinition(**vd)
        for vd in variable_definitions
    ]

    for vdef in defs:
        name = vdef.name
        val = provided_values.get(name)

        if val is None:
            if vdef.default is not None:
                val = vdef.default
            elif vdef.is_required:
                raise MissingVariableError(
                    f"Required variable '{name}' is missing and has no default value.",
                    details={"missing_variable": name},
                )
            else:
                # Optional variable without default, resolve to empty string or None
                val = ""

        # Validate type if a value is present (and not optional empty string fallback)
        if val != "" or vdef.type == VariableType.STRING:
            _check_type(name, val, vdef.type)

        resolved[name] = val

    return resolved


def _check_type(name: str, val: Any, expected_type: VariableType) -> None:
    """Strictly validate runtime value against declared VariableType."""
    if expected_type == VariableType.STRING:
        if not isinstance(val, str):
            raise VariableTypeError(
                f"Variable '{name}' expected type string, got {type(val).__name__}",
                details={
                    "variable": name,
                    "expected_type": "string",
                    "actual_type": type(val).__name__,
                },
            )
    elif expected_type == VariableType.NUMBER:
        # Note: bool is a subclass of int in Python, so exclude bool explicitly
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise VariableTypeError(
                f"Variable '{name}' expected type number, got {type(val).__name__}",
                details={
                    "variable": name,
                    "expected_type": "number",
                    "actual_type": type(val).__name__,
                },
            )
    elif expected_type == VariableType.BOOLEAN:
        if not isinstance(val, bool):
            raise VariableTypeError(
                f"Variable '{name}' expected type boolean, got {type(val).__name__}",
                details={
                    "variable": name,
                    "expected_type": "boolean",
                    "actual_type": type(val).__name__,
                },
            )
    elif expected_type == VariableType.JSON:
        if not isinstance(val, (dict, list)):
            raise VariableTypeError(
                f"Variable '{name}' expected type json (dict or list), got {type(val).__name__}",
                details={
                    "variable": name,
                    "expected_type": "json",
                    "actual_type": type(val).__name__,
                },
            )


def format_variable_value(val: Any, expected_type: VariableType | str) -> str:
    """Format a typed variable value into string for safe template insertion."""
    if isinstance(val, bool):
        return "true" if val else "false"
    elif isinstance(val, (dict, list)):
        return json.dumps(val, ensure_ascii=False)
    elif val is None:
        return ""
    return str(val)


def render_template_string(template_text: str, resolved_variables: dict[str, Any]) -> str:
    """Substitute placeholders in a template string using a single regex pass.

    Using a single regex substitution pass ensures that values containing '{{ ... }}'
    are never recursively evaluated, completely preventing template injection attacks.
    """

    def replacer(match: re.Match) -> str:
        var_name = match.group(1)
        if var_name not in resolved_variables:
            raise TemplateRenderError(f"Unresolved variable placeholder: '{{ {var_name} }}'")
        raw_val = resolved_variables[var_name]
        return format_variable_value(raw_val, type(raw_val).__name__)

    return PLACEHOLDER_REGEX.sub(replacer, template_text)


def render_messages(
    messages: list[MessageTemplate] | list[dict[str, Any]],
    variable_definitions: list[VariableDefinition] | list[dict[str, Any]],
    provided_values: dict[str, Any],
) -> list[RenderedMessage]:
    """Render a sequence of message templates with strict validation and safe substitution."""
    # 1. Verify coverage
    validate_variable_definitions_coverage(messages, variable_definitions)

    # 2. Resolve and type check variables
    resolved_vars = validate_and_resolve_variables(variable_definitions, provided_values)

    # 3. Render each message
    rendered: list[RenderedMessage] = []
    for msg in messages:
        role = msg.role if isinstance(msg, MessageTemplate) else MessageRole(msg["role"])
        template_text = msg.template if isinstance(msg, MessageTemplate) else msg["template"]
        content = render_template_string(template_text, resolved_vars)
        rendered.append(RenderedMessage(role=role, content=content))

    return rendered


def estimate_tokens(rendered_messages: list[RenderedMessage]) -> int:
    """Calculate an approximate character-based heuristic token estimate (~total_chars / 4).

    IMPORTANT DISCLAIMER:
    This function computes a fast static heuristic for rough prompt template sizing.
    It does NOT run a BPE tokenizer (such as tiktoken), does NOT reflect actual
    provider-reported token consumption, and must NEVER be used as billing evidence.
    """
    total_chars = sum(len(m.content) for m in rendered_messages)
    return max(1, total_chars // 4)
