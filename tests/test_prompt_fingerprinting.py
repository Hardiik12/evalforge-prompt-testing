"""Unit tests for the canonical prompt fingerprinting service."""

from app.schemas.prompt import (
    MessageRole,
    MessageTemplate,
    VariableDefinition,
    VariableType,
)
from app.services.fingerprint_service import (
    compute_prompt_fingerprint,
)


def test_fingerprint_prefix_and_length():
    """Verify that fingerprint format is PROMPT_V1:<64-char-hex>."""
    messages = [MessageTemplate(role=MessageRole.USER, template="Hello world")]
    fingerprint = compute_prompt_fingerprint(messages, [])

    assert fingerprint.startswith("PROMPT_V1:")
    digest = fingerprint.split("PROMPT_V1:")[1]
    assert len(digest) == 64
    assert all(c in "0123456789abcdef" for c in digest)


def test_fingerprint_determinism():
    """Verify identical inputs yield identical fingerprints."""
    messages = [
        MessageTemplate(role=MessageRole.SYSTEM, template="You are an assistant."),
        MessageTemplate(role=MessageRole.USER, template="Help me with {{ query }}"),
    ]
    variables = [
        VariableDefinition(name="query", type=VariableType.STRING, is_required=True),
    ]

    fp1 = compute_prompt_fingerprint(messages, variables)
    fp2 = compute_prompt_fingerprint(messages, variables)
    assert fp1 == fp2


def test_fingerprint_variable_order_invariance():
    """Verify that ordering of variable definitions does not change the fingerprint."""
    messages = [MessageTemplate(role=MessageRole.USER, template="{{ a }} and {{ b }}")]

    vars_order_1 = [
        VariableDefinition(name="beta", type=VariableType.STRING),
        VariableDefinition(name="alpha", type=VariableType.STRING),
    ]
    vars_order_2 = [
        VariableDefinition(name="alpha", type=VariableType.STRING),
        VariableDefinition(name="beta", type=VariableType.STRING),
    ]

    fp1 = compute_prompt_fingerprint(messages, vars_order_1)
    fp2 = compute_prompt_fingerprint(messages, vars_order_2)
    assert fp1 == fp2


def test_fingerprint_line_ending_normalization():
    """Verify that CRLF vs LF produce the same canonical fingerprint."""
    msgs_crlf = [MessageTemplate(role=MessageRole.USER, template="Line 1\r\nLine 2\r\nLine 3")]
    msgs_lf = [MessageTemplate(role=MessageRole.USER, template="Line 1\nLine 2\nLine 3")]

    fp_crlf = compute_prompt_fingerprint(msgs_crlf, [])
    fp_lf = compute_prompt_fingerprint(msgs_lf, [])
    assert fp_crlf == fp_lf


def test_fingerprint_sensitivity_to_changes():
    """Verify any mutation in template, role, or variable definitions alters the fingerprint."""
    base_messages = [MessageTemplate(role=MessageRole.USER, template="Query: {{ q }}")]
    base_vars = [VariableDefinition(name="q", type=VariableType.STRING)]
    base_fp = compute_prompt_fingerprint(base_messages, base_vars)

    # Change template content
    changed_template = [MessageTemplate(role=MessageRole.USER, template="Query: {{ q }}!")]
    assert compute_prompt_fingerprint(changed_template, base_vars) != base_fp

    # Change role
    changed_role = [MessageTemplate(role=MessageRole.SYSTEM, template="Query: {{ q }}")]
    assert compute_prompt_fingerprint(changed_role, base_vars) != base_fp

    # Change variable type
    changed_var_type = [VariableDefinition(name="q", type=VariableType.NUMBER)]
    assert compute_prompt_fingerprint(base_messages, changed_var_type) != base_fp

    # Add a message
    added_msg = base_messages + [MessageTemplate(role=MessageRole.ASSISTANT, template="Ack")]
    assert compute_prompt_fingerprint(added_msg, base_vars) != base_fp
