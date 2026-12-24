"""Tests for deterministic MockProviderAdapter and simulation fixtures."""

import pytest

from app.core.provider.exceptions import (
    ProviderAmbiguousTimeoutError,
    ProviderAuthenticationError,
    ProviderBadRequestError,
    ProviderConnectionError,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.core.provider.mock_adapter import MockProviderAdapter, MockRule
from app.core.provider.types import ProviderMessage, ProviderRequest


@pytest.fixture
def base_request() -> ProviderRequest:
    return ProviderRequest(
        request_id="req-mock-001",
        model="mock-model",
        messages=[
            ProviderMessage(role="system", content="System instruction"),
            ProviderMessage(role="user", content="Test mock execution"),
        ],
    )


@pytest.mark.anyio
async def test_mock_provider_success(base_request):
    """Verify standard deterministic mock execution."""
    adapter = MockProviderAdapter()
    resp = await adapter.generate(base_request)

    assert resp.is_mock is True
    assert resp.provider == "mock"
    assert resp.model == "mock-model"
    assert resp.text_content == "Mock synthetic completion output."
    assert resp.finish_reason == "stop"
    assert resp.http_status == 200
    assert resp.usage.input_tokens == 15
    assert resp.usage.output_tokens == 8
    assert resp.usage.total_tokens == 23


@pytest.mark.anyio
async def test_mock_provider_rule_matching():
    """Verify rule dispatching by model and message contents."""
    rules = [
        MockRule(match_model="custom-fast", response_text="Fast response", latency_ms=5),
        MockRule(
            match_text="french", response_text="Bonjour le monde", input_tokens=10, output_tokens=4
        ),
    ]
    adapter = MockProviderAdapter(rules=rules)

    # 1. Match by model
    req_fast = ProviderRequest(
        request_id="req-fast",
        model="custom-fast",
        messages=[ProviderMessage(role="user", content="Any text")],
    )
    resp_fast = await adapter.generate(req_fast)
    assert resp_fast.text_content == "Fast response"
    assert resp_fast.latency_ms == 5

    # 2. Match by text
    req_french = ProviderRequest(
        request_id="req-french",
        model="other-model",
        messages=[ProviderMessage(role="user", content="Translate to french please")],
    )
    resp_french = await adapter.generate(req_french)
    assert resp_french.text_content == "Bonjour le monde"
    assert resp_french.usage.input_tokens == 10

    # 3. Default fallback
    req_default = ProviderRequest(
        request_id="req-def",
        model="other-model",
        messages=[ProviderMessage(role="user", content="Unmatched")],
    )
    resp_def = await adapter.generate(req_default)
    assert resp_def.text_content == "Mock synthetic completion output."


@pytest.mark.anyio
async def test_mock_provider_empty_and_invalid_response(base_request):
    """Verify empty response content and invalid response error injection."""
    # Empty response
    empty_adapter = MockProviderAdapter(
        default_rule=MockRule(response_text="", finish_reason="stop")
    )
    empty_resp = await empty_adapter.generate(base_request)
    assert empty_resp.text_content == ""

    # Injected invalid response
    invalid_adapter = MockProviderAdapter(default_rule=MockRule(inject_error="INVALID_RESPONSE"))
    with pytest.raises(ProviderInvalidResponseError) as exc_info:
        await invalid_adapter.generate(base_request)
    assert exc_info.value.is_retryable is False
    assert exc_info.value.is_ambiguous is False


@pytest.mark.anyio
async def test_mock_provider_auth_failure(base_request):
    """Verify authentication error injection."""
    adapter = MockProviderAdapter(default_rule=MockRule(inject_error="AUTH"))
    with pytest.raises(ProviderAuthenticationError) as exc_info:
        await adapter.generate(base_request)
    assert exc_info.value.http_status == 401
    assert exc_info.value.is_retryable is False


@pytest.mark.anyio
async def test_mock_provider_bad_request(base_request):
    """Verify invalid request error injection."""
    adapter = MockProviderAdapter(default_rule=MockRule(inject_error="BAD_REQUEST"))
    with pytest.raises(ProviderBadRequestError) as exc_info:
        await adapter.generate(base_request)
    assert exc_info.value.http_status == 400
    assert exc_info.value.is_retryable is False


@pytest.mark.anyio
async def test_mock_provider_rate_limited(base_request):
    """Verify HTTP 429 rate limit error injection with Retry-After simulation."""
    adapter = MockProviderAdapter(
        default_rule=MockRule(inject_error="RATE_LIMIT", retry_after_seconds=3.5)
    )
    with pytest.raises(ProviderRateLimitError) as exc_info:
        await adapter.generate(base_request)
    assert exc_info.value.http_status == 429
    assert exc_info.value.is_retryable is True
    assert exc_info.value.retry_after_seconds == 3.5


@pytest.mark.anyio
async def test_mock_provider_server_error(base_request):
    """Verify HTTP 503 provider unavailable error injection."""
    adapter = MockProviderAdapter(default_rule=MockRule(inject_error="SERVER_ERROR"))
    with pytest.raises(ProviderUnavailableError) as exc_info:
        await adapter.generate(base_request)
    assert exc_info.value.http_status == 503
    assert exc_info.value.is_retryable is True


@pytest.mark.anyio
async def test_mock_provider_timeout_and_connection_error(base_request):
    """Verify pre-transmission timeout and connection errors."""
    # Timeout
    timeout_adapter = MockProviderAdapter(default_rule=MockRule(inject_error="TIMEOUT"))
    with pytest.raises(ProviderTimeoutError) as exc_info:
        await timeout_adapter.generate(base_request)
    assert exc_info.value.is_retryable is True
    assert exc_info.value.is_ambiguous is False

    # Connection drop
    conn_adapter = MockProviderAdapter(default_rule=MockRule(inject_error="CONNECTION_ERROR"))
    with pytest.raises(ProviderConnectionError) as exc_info2:
        await conn_adapter.generate(base_request)
    assert exc_info2.value.is_retryable is True
    assert exc_info2.value.is_ambiguous is False


@pytest.mark.anyio
async def test_mock_provider_ambiguous_timeout(base_request):
    """Verify post-transmission ambiguous timeout classification."""
    adapter = MockProviderAdapter(default_rule=MockRule(inject_error="AMBIGUOUS_TIMEOUT"))
    with pytest.raises(ProviderAmbiguousTimeoutError) as exc_info:
        await adapter.generate(base_request)
    assert exc_info.value.http_status == 504
    assert exc_info.value.is_ambiguous is True
    assert exc_info.value.is_retryable is False


@pytest.mark.anyio
async def test_mock_provider_transient_failure_recovery(base_request):
    """Verify fail_attempts parameter: fails N times then succeeds deterministically."""
    # Rule fails on attempt 1 and 2, then succeeds on attempt 3
    rule = MockRule(
        inject_error="SERVER_ERROR",
        fail_attempts=2,
        response_text="Recovered on attempt 3",
    )
    adapter = MockProviderAdapter(default_rule=rule)

    # Attempt 1 -> fails
    with pytest.raises(ProviderUnavailableError):
        await adapter.generate(base_request)

    # Attempt 2 -> fails
    with pytest.raises(ProviderUnavailableError):
        await adapter.generate(base_request)

    # Attempt 3 -> succeeds
    resp = await adapter.generate(base_request)
    assert resp.text_content == "Recovered on attempt 3"
    assert resp.is_mock is True


@pytest.mark.anyio
async def test_mock_provider_health_check():
    """Verify mock health check."""
    adapter = MockProviderAdapter()
    assert await adapter.health_check() is True
