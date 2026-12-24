"""Centralized credential detection and security scanning service for evaluation datasets."""

import re
from typing import Any

from app.core.exceptions import SecretDetectedError

# Configurable regex detectors for API keys, tokens, and private keys
DETECTOR_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"sk-[a-zA-Z0-9]{20,}"), "OpenAI API key"),
    (re.compile(r"sk-proj-[a-zA-Z0-9_\-]{20,}"), "OpenAI Project key"),
    (re.compile(r"sk-ant-[a-zA-Z0-9_\-]{20,}"), "Anthropic API key"),
    (re.compile(r"Bearer\s+[a-zA-Z0-9_\-\.]{20,}", re.IGNORECASE), "Bearer Token"),
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), "Private Key Header"),
    (re.compile(r"gh[pousr]_[a-zA-Z0-9]{36,}"), "GitHub Token"),
    (
        re.compile(r"(?:A3T[A-Z0-9]|AKIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ASIA)[A-Z0-9]{16}"),
        "AWS Access Key",
    ),
    (re.compile(r"xox[baprs]-[0-9a-zA-Z]{10,}"), "Slack Token"),
]

SUSPICIOUS_KEY_NAMES = {
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "private_key",
    "access_token",
    "auth_token",
    "secret_key",
    "client_secret",
    "credential",
}

SAFE_PLACEHOLDERS = {
    "dummy",
    "test",
    "fake",
    "placeholder",
    "example",
    "sample",
    "none",
    "xxxx",
    "changeme",
    "mock",
    "null",
    "undefined",
}


class SecretViolation:
    """Represents a detected credential violation without revealing the secret value."""

    def __init__(self, field_path: str, detector_label: str) -> None:
        self.field_path = field_path
        self.detector_label = detector_label

    def to_dict(self) -> dict[str, str]:
        return {
            "field": self.field_path,
            "rule": self.detector_label,
            "remediation": f"Remove sensitive credential detected at '{self.field_path}'.",
        }

    def __repr__(self) -> str:
        return f"<SecretViolation rule='{self.detector_label}' field='{self.field_path}'>"


def scan_value_for_secrets(value: Any, current_path: str = "root") -> list[SecretViolation]:
    """Recursively scan an arbitrary value or JSON-like structure for potential credentials."""
    violations: list[SecretViolation] = []

    if isinstance(value, str):
        for pattern, label in DETECTOR_PATTERNS:
            if pattern.search(value):
                violations.append(SecretViolation(current_path, label))
    elif isinstance(value, dict):
        for k, v in value.items():
            k_str = str(k).strip()
            k_lower = k_str.lower()
            child_path = f"{current_path}.{k_str}" if current_path != "root" else k_str

            # Check suspicious key names with non-placeholder values
            if k_lower in SUSPICIOUS_KEY_NAMES and isinstance(v, str):
                v_clean = v.strip().lower()
                if len(v) >= 8 and not any(
                    placeholder in v_clean for placeholder in SAFE_PLACEHOLDERS
                ):
                    violations.append(
                        SecretViolation(child_path, f"Suspicious credential key '{k_str}'")
                    )

            violations.extend(scan_value_for_secrets(v, child_path))
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            violations.extend(scan_value_for_secrets(item, f"{current_path}[{idx}]"))

    return violations


def scan_user_persisted_fields(entity_name: str, fields: dict[str, Any]) -> list[SecretViolation]:
    """Audit user-controlled persisted fields across TestCase and TestSuite models."""
    violations: list[SecretViolation] = []
    for field_name, field_value in fields.items():
        if field_value is None:
            continue
        field_path = f"{entity_name}.{field_name}"
        violations.extend(scan_value_for_secrets(field_value, field_path))
    return violations


def validate_no_secrets_in_fields(entity_name: str, fields: dict[str, Any]) -> None:
    """Enforce that persisted fields contain zero detected credentials.

    Raises SecretDetectedError with sanitized problem details if violations are found.
    NEVER logs or outputs the secret text.
    """
    violations = scan_user_persisted_fields(entity_name, fields)
    if violations:
        violation_dicts = [v.to_dict() for v in violations]
        summary = ", ".join(f"{v.field_path} ({v.detector_label})" for v in violations)
        raise SecretDetectedError(
            f"Potential credentials or secrets detected in {entity_name}: {summary}. Values must be removed prior to persistence.",
            details={"violations": violation_dicts},
        )
