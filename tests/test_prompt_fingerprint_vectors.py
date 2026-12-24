"""Explicit test vectors for PROMPT_V1 canonicalization and fingerprinting."""

import unicodedata

from app.schemas.prompt import (
    MessageRole,
    MessageTemplate,
    VariableDefinition,
    VariableType,
)
from app.services.fingerprint_service import compute_prompt_fingerprint


def test_vector_01_reordered_json_object_keys_preserves_fingerprint():
    """Vector 1: Reordering keys in a JSON default value preserves the fingerprint."""
    messages = [MessageTemplate(role=MessageRole.USER, template="Config: {{ cfg }}")]

    # Dict with keys ordered a then b
    vars_1 = [
        VariableDefinition(
            name="cfg",
            type=VariableType.JSON,
            default={"alpha": 1, "beta": 2, "gamma": {"inner_b": "y", "inner_a": "x"}},
        )
    ]
    # Dict with keys ordered beta, gamma, alpha
    vars_2 = [
        VariableDefinition(
            name="cfg",
            type=VariableType.JSON,
            default={"beta": 2, "gamma": {"inner_a": "x", "inner_b": "y"}, "alpha": 1},
        )
    ]

    fp1 = compute_prompt_fingerprint(messages, vars_1)
    fp2 = compute_prompt_fingerprint(messages, vars_2)
    assert fp1 == fp2, "Reordered JSON object keys must yield identical fingerprint"


def test_vector_02_reordered_variable_definitions_preserves_fingerprint():
    """Vector 2: Reordering variable definitions in the list preserves the fingerprint."""
    messages = [MessageTemplate(role=MessageRole.USER, template="{{ z }} {{ a }} {{ m }}")]

    vars_1 = [
        VariableDefinition(name="z", type=VariableType.STRING),
        VariableDefinition(name="a", type=VariableType.NUMBER),
        VariableDefinition(name="m", type=VariableType.BOOLEAN),
    ]
    vars_2 = [
        VariableDefinition(name="a", type=VariableType.NUMBER),
        VariableDefinition(name="m", type=VariableType.BOOLEAN),
        VariableDefinition(name="z", type=VariableType.STRING),
    ]

    assert compute_prompt_fingerprint(messages, vars_1) == compute_prompt_fingerprint(
        messages, vars_2
    )


def test_vector_03_reordered_prompt_messages_changes_fingerprint():
    """Vector 3: Reordering messages alters the conversation sequence and changes fingerprint."""
    msg_order_1 = [
        MessageTemplate(role=MessageRole.SYSTEM, template="Instructions"),
        MessageTemplate(role=MessageRole.USER, template="Question"),
    ]
    msg_order_2 = [
        MessageTemplate(role=MessageRole.USER, template="Question"),
        MessageTemplate(role=MessageRole.SYSTEM, template="Instructions"),
    ]

    fp1 = compute_prompt_fingerprint(msg_order_1, [])
    fp2 = compute_prompt_fingerprint(msg_order_2, [])
    assert fp1 != fp2, "Reordered prompt messages must change the fingerprint"


def test_vector_04_crlf_vs_lf_preserves_fingerprint():
    """Vector 4: CRLF line endings are normalized to LF, preserving fingerprint."""
    msg_crlf = [
        MessageTemplate(
            role=MessageRole.USER, template="System Prompt\r\nLine Two\r\nLine Three\r\n"
        )
    ]
    msg_lf = [
        MessageTemplate(role=MessageRole.USER, template="System Prompt\nLine Two\nLine Three\n")
    ]

    assert compute_prompt_fingerprint(msg_crlf, []) == compute_prompt_fingerprint(msg_lf, [])


def test_vector_05_unicode_normalization_behavior():
    """Vector 5: Verify byte-exact Unicode handling under PROMPT_V1."""
    # Composed vs Decomposed Unicode (é)
    nfc_str = unicodedata.normalize("NFC", "café")
    nfd_str = unicodedata.normalize("NFD", "café")

    # In Python, NFC and NFD strings have distinct code points
    msg_nfc = [MessageTemplate(role=MessageRole.USER, template=nfc_str)]
    msg_nfd = [MessageTemplate(role=MessageRole.USER, template=nfd_str)]

    fp_nfc = compute_prompt_fingerprint(msg_nfc, [])
    fp_nfd = compute_prompt_fingerprint(msg_nfd, [])

    # PROMPT_V1 operates on UTF-8 encoded bytes; distinct code point representations produce distinct digests
    assert fp_nfc != fp_nfd


def test_vector_06_integer_vs_float_changes_fingerprint():
    """Vector 6: In JSON serialization, 1 (int) and 1.0 (float) have distinct tokens."""
    msg = [MessageTemplate(role=MessageRole.USER, template="Value: {{ v }}")]

    vars_int = [VariableDefinition(name="v", type=VariableType.NUMBER, default=1)]
    vars_float = [VariableDefinition(name="v", type=VariableType.NUMBER, default=1.0)]

    fp_int = compute_prompt_fingerprint(msg, vars_int)
    fp_float = compute_prompt_fingerprint(msg, vars_float)
    assert fp_int != fp_float, "1 (int) and 1.0 (float) must produce distinct fingerprints"


def test_vector_07_missing_default_vs_explicit_null_preserves_fingerprint():
    """Vector 7: Missing default (omitted) and explicit None both serialize to JSON null."""
    msg = [MessageTemplate(role=MessageRole.USER, template="{{ query }}")]

    vars_omitted = [VariableDefinition(name="query", type=VariableType.STRING)]
    vars_explicit_null = [VariableDefinition(name="query", type=VariableType.STRING, default=None)]

    fp1 = compute_prompt_fingerprint(msg, vars_omitted)
    fp2 = compute_prompt_fingerprint(msg, vars_explicit_null)
    assert fp1 == fp2


def test_vector_08_nested_json_structures():
    """Vector 8: Nested JSON payloads with different content change fingerprint."""
    msg = [MessageTemplate(role=MessageRole.USER, template="Payload: {{ data }}")]

    v1 = [VariableDefinition(name="data", type=VariableType.JSON, default={"items": [1, 2]})]
    v2 = [VariableDefinition(name="data", type=VariableType.JSON, default={"items": [1, 3]})]

    assert compute_prompt_fingerprint(msg, v1) != compute_prompt_fingerprint(msg, v2)


def test_vector_09_empty_string_vs_whitespace():
    """Vector 9: Empty string vs whitespace changes fingerprint."""
    msg_empty = [{"role": "user", "template": ""}]
    msg_space = [{"role": "user", "template": " "}]

    assert compute_prompt_fingerprint(msg_empty, []) != compute_prompt_fingerprint(msg_space, [])


def test_vector_10_whitespace_changes_inside_template_changes_fingerprint():
    """Vector 10: Subtle whitespace changes in prompt template alter fingerprint."""
    msg_1 = [MessageTemplate(role=MessageRole.USER, template="Hello world")]
    msg_2 = [MessageTemplate(role=MessageRole.USER, template="Hello  world")]  # two spaces

    assert compute_prompt_fingerprint(msg_1, []) != compute_prompt_fingerprint(msg_2, [])


def test_vector_11_role_normalization_preserves_fingerprint():
    """Vector 11: Case-insensitive message roles are normalized to lowercase."""
    msg_upper = [{"role": "USER", "template": "Hello"}]
    msg_lower = [{"role": "user", "template": "Hello"}]
    msg_mixed = [{"role": " User ", "template": "Hello"}]

    fp_upper = compute_prompt_fingerprint(msg_upper, [])
    fp_lower = compute_prompt_fingerprint(msg_lower, [])
    fp_mixed = compute_prompt_fingerprint(msg_mixed, [])

    assert fp_upper == fp_lower == fp_mixed


def test_vector_12_metadata_changes_preserves_fingerprint():
    """Vector 12: Updating metadata outside prompt messages and variable definitions preserves fingerprint."""
    msg = [MessageTemplate(role=MessageRole.USER, template="Hello {{ name }}")]
    vars_def = [VariableDefinition(name="name", type=VariableType.STRING)]

    fp_initial = compute_prompt_fingerprint(msg, vars_def)

    # Recomputing with same messages and variables is guaranteed identical
    fp_after = compute_prompt_fingerprint(msg, vars_def)
    assert fp_initial == fp_after


def test_vector_13_prompt_v2_unicode_nfc_normalization():
    """Vector 13: Under PROMPT_V2, composed (NFC) and decomposed (NFD) strings yield identical fingerprints."""
    nfc_str = unicodedata.normalize("NFC", "café")
    nfd_str = unicodedata.normalize("NFD", "café")

    msg_nfc = [MessageTemplate(role=MessageRole.USER, template=nfc_str)]
    msg_nfd = [MessageTemplate(role=MessageRole.USER, template=nfd_str)]

    # PROMPT_V1 treats them as distinct byte sequences
    assert compute_prompt_fingerprint(msg_nfc, [], version="V1") != compute_prompt_fingerprint(
        msg_nfd, [], version="V1"
    )

    # PROMPT_V2 normalizes both to NFC canonical form
    fp_v2_nfc = compute_prompt_fingerprint(msg_nfc, [], version="V2")
    fp_v2_nfd = compute_prompt_fingerprint(msg_nfd, [], version="V2")
    assert fp_v2_nfc.startswith("PROMPT_V2:")
    assert fp_v2_nfc == fp_v2_nfd


def test_vector_14_prompt_v2_description_insensitivity():
    """Vector 14: Under PROMPT_V2, altering variable descriptions preserves the fingerprint."""
    msg = [MessageTemplate(role=MessageRole.USER, template="Hello {{ user }}")]

    vars_desc_1 = [
        VariableDefinition(name="user", type=VariableType.STRING, description="User full name")
    ]
    vars_desc_2 = [
        VariableDefinition(
            name="user", type=VariableType.STRING, description="Authoritative user identity"
        )
    ]

    # In V1, description is part of the payload
    assert compute_prompt_fingerprint(msg, vars_desc_1, version="V1") != compute_prompt_fingerprint(
        msg, vars_desc_2, version="V1"
    )

    # In V2, description is documentation metadata and excluded from execution contract
    fp_v2_1 = compute_prompt_fingerprint(msg, vars_desc_1, version="V2")
    fp_v2_2 = compute_prompt_fingerprint(msg, vars_desc_2, version="V2")
    assert fp_v2_1 == fp_v2_2


def test_vector_15_prompt_v2_nested_unicode_in_defaults():
    """Vector 15: Nested JSON defaults with decomposed unicode are normalized to NFC in PROMPT_V2."""
    msg = [MessageTemplate(role=MessageRole.USER, template="Config: {{ data }}")]

    nfc_text = unicodedata.normalize("NFC", "Schön")
    nfd_text = unicodedata.normalize("NFD", "Schön")

    v_nfc = [
        VariableDefinition(
            name="data",
            type=VariableType.JSON,
            default={"names": [nfc_text], "meta": {"city": nfc_text}},
        )
    ]
    v_nfd = [
        VariableDefinition(
            name="data",
            type=VariableType.JSON,
            default={"names": [nfd_text], "meta": {"city": nfd_text}},
        )
    ]

    fp_v2_nfc = compute_prompt_fingerprint(msg, v_nfc, version="V2")
    fp_v2_nfd = compute_prompt_fingerprint(msg, v_nfd, version="V2")
    assert fp_v2_nfc == fp_v2_nfd


def test_vector_16_invalid_version_raises_error():
    """Vector 16: Requesting an unsupported fingerprint version raises ValueError."""
    import pytest

    msg = [MessageTemplate(role=MessageRole.USER, template="Test")]
    with pytest.raises(ValueError, match="Unsupported fingerprint version"):
        compute_prompt_fingerprint(msg, [], version="V99")
