"""Tests for ambiguous outcome protection against duplicate billing, and secret payload redaction."""

import httpx
import pytest

from app.core.provider.exceptions import ProviderAmbiguousTimeoutError
from app.core.provider.http_client import ResilientHttpClient, RetryConfig
from app.core.provider.redaction import (
    redact_sensitive_headers,
    redact_text,
    sanitize_for_persistence,
)


@pytest.mark.anyio
async def test_ambiguous_outcome_default_non_retry():
    """Verify that network drops occurring after request transmission are NEVER blindly retried by default."""
    attempt_count = 0

    async def read_timeout_after_send(client):
        nonlocal attempt_count
        attempt_count += 1
        request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
        # ReadTimeout happens AFTER headers/body have flushed to wire
        raise httpx.ReadTimeout("Server did not send response in 30s", request=request)

    # Default: allow_ambiguous_retries is False
    client = ResilientHttpClient(
        retry_config=RetryConfig(max_retries=3, allow_ambiguous_retries=False)
    )

    with pytest.raises(ProviderAmbiguousTimeoutError) as exc_info:
        await client.execute_request_with_retries(
            provider="openai",
            model="gpt-4o",
            request_func=read_timeout_after_send,
        )

    assert exc_info.value.is_ambiguous is True
    assert exc_info.value.is_retryable is False
    # CRITICAL: Attempt count MUST be exactly 1 to avoid duplicate billing
    assert attempt_count == 1


@pytest.mark.anyio
async def test_ambiguous_outcome_explicit_opt_in():
    """Verify that ambiguous outcomes are only retried when allow_ambiguous_retries is explicitly true."""
    attempt_count = 0
    sleeps = []

    async def fake_sleep(d):
        sleeps.append(d)

    async def persistent_ambiguous_timeout(client):
        nonlocal attempt_count
        attempt_count += 1
        request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
        raise httpx.ReadTimeout("Socket timeout after transmission", request=request)

    # Explicit override: allow_ambiguous_retries = True with max_retries = 2 (total 3 attempts)
    client = ResilientHttpClient(
        retry_config=RetryConfig(
            max_retries=2, allow_ambiguous_retries=True, base_delay_seconds=0.1
        ),
        sleep_fn=fake_sleep,
    )

    with pytest.raises(ProviderAmbiguousTimeoutError):
        await client.execute_request_with_retries(
            provider="openai",
            model="gpt-4o",
            request_func=persistent_ambiguous_timeout,
        )

    assert attempt_count == 3
    assert len(sleeps) == 2


@pytest.mark.anyio
async def test_504_gateway_timeout_is_classified_as_ambiguous():
    """Verify HTTP 504 from cloud gateway is classified as ambiguous and not retried by default."""
    attempt_count = 0

    async def gateway_timeout_call(client):
        nonlocal attempt_count
        attempt_count += 1
        request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        response = httpx.Response(
            504, text="504 Gateway Timeout: Cloudflare origin timeout", request=request
        )
        raise httpx.HTTPStatusError("504", request=request, response=response)

    client = ResilientHttpClient(
        retry_config=RetryConfig(max_retries=3, allow_ambiguous_retries=False)
    )

    with pytest.raises(ProviderAmbiguousTimeoutError) as exc_info:
        await client.execute_request_with_retries(
            provider="anthropic",
            model="claude-3-5-sonnet-20241022",
            request_func=gateway_timeout_call,
        )

    assert exc_info.value.http_status == 504
    assert exc_info.value.is_ambiguous is True
    assert attempt_count == 1


def test_sensitive_header_redaction():
    """Verify authorization, cookie, and key headers are completely redacted."""
    headers = {
        "Authorization": "Bearer sk-proj-1234567890abcdef1234567890abcdef",
        "x-api-key": "sk-ant-api03-1234567890abcdef1234567890abcdef",
        "Content-Type": "application/json",
        "User-Agent": "EvalForge-Runner/1.0",
        "Cookie": "session=xyz123abc456",
        "Custom-Token": "secret-value",
    }
    redacted = redact_sensitive_headers(headers)

    assert redacted["Authorization"] == "[REDACTED_HEADER]"
    assert redacted["x-api-key"] == "[REDACTED_HEADER]"
    assert redacted["Cookie"] == "[REDACTED_HEADER]"
    assert redacted["Custom-Token"] == "[REDACTED_HEADER]"
    assert redacted["Content-Type"] == "application/json"
    assert redacted["User-Agent"] == "EvalForge-Runner/1.0"


def test_string_text_redaction():
    """Verify API keys and high-entropy secrets in text strings are replaced with safe markers."""
    text1 = "Connecting with key sk-123456789012345678901234 to endpoint"
    sanitized1 = redact_text(text1)
    assert "sk-1234567890" not in sanitized1
    assert "[REDACTED_OPENAI_API_KEY]" in sanitized1

    text2 = "Using Anthropic token sk-ant-123456789012345678901234"
    sanitized2 = redact_text(text2)
    assert "sk-ant-" not in sanitized2
    assert "[REDACTED_ANTHROPIC_API_KEY]" in sanitized2

    text3 = "AWS credentials: AKIAIOSFODNN7EXAMPLE"
    sanitized3 = redact_text(text3)
    assert "AKIAIOSFODNN7EXAMPLE" not in sanitized3
    assert "[REDACTED_AWS_ACCESS_KEY]" in sanitized3


def test_recursive_payload_redaction():
    """Verify nested dictionary and list payloads have credential keys and secret values masked."""
    payload = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": "Assistant prompt with sk-123456789012345678901234"},
            {"role": "user", "content": "Hello"},
        ],
        "credentials": {
            "api_key": "raw-secret-key",
            "password": "super-secret-password",
            "token": "token-12345",
        },
        "meta": [
            {"secret_name": "db_auth", "auth_token": "bearer-secret"},
            {"safe_field": "normal text"},
        ],
    }

    sanitized = sanitize_for_persistence(payload)

    # Check key-based redactions
    assert sanitized["credentials"]["api_key"] == "[REDACTED_CREDENTIAL]"
    assert sanitized["credentials"]["password"] == "[REDACTED_CREDENTIAL]"
    assert sanitized["credentials"]["token"] == "[REDACTED_CREDENTIAL]"
    assert sanitized["meta"][0]["auth_token"] == "[REDACTED_CREDENTIAL]"

    # Check text-based pattern redaction
    assert "sk-1234567890" not in sanitized["messages"][0]["content"]
    assert "[REDACTED_OPENAI_API_KEY]" in sanitized["messages"][0]["content"]

    # Check safe fields preserved
    assert sanitized["model"] == "gpt-4o"
    assert sanitized["messages"][1]["content"] == "Hello"
    assert sanitized["meta"][1]["safe_field"] == "normal text"
