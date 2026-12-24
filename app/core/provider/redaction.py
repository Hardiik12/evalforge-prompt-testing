"""Cryptographic and sensitive payload redaction engine for provider interactions."""

from typing import Any

from app.services.secret_scanner import DETECTOR_PATTERNS, SUSPICIOUS_KEY_NAMES

SENSITIVE_HEADER_NAMES = {
    "authorization",
    "x-api-key",
    "api-key",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-auth-token",
}


def redact_text(text: str) -> str:
    """Sanitize strings by masking known API keys, tokens, and high-entropy secrets."""
    if not isinstance(text, str):
        return text

    sanitized = text
    for pattern, label in DETECTOR_PATTERNS:
        replacement = f"[REDACTED_{label.upper().replace(' ', '_')}]"
        sanitized = pattern.sub(replacement, sanitized)

    return sanitized


def redact_sensitive_headers(headers: dict[str, str]) -> dict[str, str]:
    """Return a copy of headers with sensitive authorization and cookie tokens masked."""
    sanitized: dict[str, str] = {}
    for k, v in headers.items():
        k_lower = k.lower().strip()
        if (
            k_lower in SENSITIVE_HEADER_NAMES
            or "auth" in k_lower
            or "token" in k_lower
            or "secret" in k_lower
        ):
            sanitized[k] = "[REDACTED_HEADER]"
        else:
            sanitized[k] = redact_text(v)
    return sanitized


def redact_payload(data: Any) -> Any:
    """Recursively redact sensitive fields and credential substrings in arbitrary JSON structures."""
    if isinstance(data, dict):
        sanitized_dict: dict[str, Any] = {}
        for k, v in data.items():
            k_lower = str(k).lower().strip()
            if k_lower in SUSPICIOUS_KEY_NAMES or any(
                s in k_lower for s in ("secret", "token", "password", "api_key", "auth_header")
            ):
                sanitized_dict[k] = "[REDACTED_CREDENTIAL]"
            else:
                sanitized_dict[k] = redact_payload(v)
        return sanitized_dict
    elif isinstance(data, list):
        return [redact_payload(item) for item in data]
    elif isinstance(data, str):
        return redact_text(data)
    else:
        return data


def sanitize_for_persistence(data: Any) -> Any:
    """Prepare payload dictionary or string for safe database persistence."""
    if data is None:
        return None
    return redact_payload(data)
