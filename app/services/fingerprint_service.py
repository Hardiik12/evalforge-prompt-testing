"""Canonical fingerprinting service for prompt templates and variable schemas."""

import hashlib
import json
import unicodedata
from typing import Any

from app.schemas.prompt import MessageTemplate, VariableDefinition


def normalize_line_endings(text: str) -> str:
    """Normalize carriage returns and standard newlines."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def normalize_unicode_nfc(value: Any) -> Any:
    """Recursively normalize strings to Unicode NFC canonical decomposition followed by canonical composition."""
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    elif isinstance(value, dict):
        return {normalize_unicode_nfc(k): normalize_unicode_nfc(v) for k, v in value.items()}
    elif isinstance(value, list):
        return [normalize_unicode_nfc(item) for item in value]
    return value


def build_canonical_payload(
    messages: list[MessageTemplate] | list[dict[str, Any]],
    variable_definitions: list[VariableDefinition] | list[dict[str, Any]],
    version: str = "V1",
) -> dict[str, Any]:
    """Build a deterministic, sorted data structure representing a prompt version."""
    v_norm = version.upper().removeprefix("PROMPT_")
    if v_norm not in ("V1", "V2"):
        raise ValueError(
            f"Unsupported fingerprint version: '{version}'. Supported versions: 'V1', 'V2'"
        )

    is_v2 = v_norm == "V2"

    # Canonical messages (preserving sequence)
    canonical_messages = []
    for msg in messages:
        role = msg.role.value if isinstance(msg, MessageTemplate) else str(msg["role"]).lower()
        template = msg.template if isinstance(msg, MessageTemplate) else str(msg["template"])

        cleaned_template = normalize_line_endings(template)
        if is_v2:
            cleaned_template = normalize_unicode_nfc(cleaned_template)

        canonical_messages.append(
            {
                "role": role.lower().strip(),
                "template": cleaned_template,
            }
        )

    # Canonical variables (sorted deterministically by name)
    canonical_vars = []
    for vd in variable_definitions:
        name = vd.name if isinstance(vd, VariableDefinition) else str(vd["name"])
        vtype = vd.type.value if isinstance(vd, VariableDefinition) else str(vd["type"]).lower()
        is_required = (
            vd.is_required
            if isinstance(vd, VariableDefinition)
            else bool(vd.get("is_required", True))
        )
        default = vd.default if isinstance(vd, VariableDefinition) else vd.get("default")
        desc = vd.description if isinstance(vd, VariableDefinition) else vd.get("description")

        if is_v2:
            name = normalize_unicode_nfc(name.strip())
            default = normalize_unicode_nfc(default)
            # In V2, description is documentation metadata and excluded from execution contract
            canonical_vars.append(
                {
                    "default": default,
                    "is_required": is_required,
                    "name": name,
                    "type": vtype.lower().strip(),
                }
            )
        else:
            canonical_vars.append(
                {
                    "name": name,
                    "type": vtype.lower().strip(),
                    "is_required": is_required,
                    "default": default,
                    "description": desc or None,
                }
            )

    canonical_vars.sort(key=lambda x: x["name"])

    return {
        "messages": canonical_messages,
        "variable_definitions": canonical_vars,
    }


def compute_prompt_fingerprint(
    messages: list[MessageTemplate] | list[dict[str, Any]],
    variable_definitions: list[VariableDefinition] | list[dict[str, Any]],
    version: str = "V1",
) -> str:
    """Calculate deterministic SHA-256 fingerprint with PROMPT_V1: or PROMPT_V2: prefix."""
    v_norm = version.upper().removeprefix("PROMPT_")
    if v_norm not in ("V1", "V2"):
        raise ValueError(
            f"Unsupported fingerprint version: '{version}'. Supported versions: 'V1', 'V2'"
        )

    prefix = f"PROMPT_{v_norm}"
    payload = build_canonical_payload(messages, variable_definitions, version=version)
    canonical_json = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"
