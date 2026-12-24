"""Unit and contract tests for OpenAIProviderAdapter and network resilience."""

import json
import os
from typing import Any

import httpx
import pytest

from app.core.provider.exceptions import (
    ProviderAmbiguousTimeoutError,
    ProviderAuthenticationError,
    ProviderAuthorizationError,
    ProviderErrorCategory,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.core.provider.http_client import (
    AttemptTelemetry,
    ResilientHttpClient,
    RetryConfig,
)
from app.core.provider.openai_adapter import OpenAIProviderAdapter
from app.core.provider.types import ProviderMessage, ProviderRequest


@pytest.fixture
def sample_request() -> ProviderRequest:
    return ProviderRequest(
        request_id="req-unit-test-1",
        model="gpt-4o-mini",
        messages=[
            ProviderMessage(role="system", content="You are a helpful assistant."),
            ProviderMessage(role="user", content="Translate 'hello' to French."),
        ],
        temperature=0.0,
        top_p=1.0,
        max_tokens=64,
        idempotency_key="idemp-unit-1",
    )


@pytest.mark.anyio
async def test_openai_adapter_missing_api_key(sample_request: ProviderRequest):
    """Verify adapter raises ProviderAuthenticationError if API key is missing."""
    adapter = OpenAIProviderAdapter(api_key="")
    with pytest.raises(ProviderAuthenticationError) as exc_info:
        await adapter.generate(sample_request)

    assert exc_info.value.category == ProviderErrorCategory.AUTHENTICATION_ERROR
    assert "OPENAI_API_KEY" in exc_info.value.message
    assert exc_info.value.is_retryable is False
    assert await adapter.health_check() is False
    await adapter.close()


@pytest.mark.anyio
async def test_openai_adapter_success_parsing(sample_request: ProviderRequest):
    """Verify normal 200 OK OpenAI response is parsed into normalized ProviderResponse."""
    openai_response_payload = {
        "id": "chatcmpl-test-xyz123",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "gpt-4o-mini",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Bonjour"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 18,
            "completion_tokens": 3,
            "total_tokens": 21,
        },
    }

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer sk-test-key-1234567890"
        assert request.headers["Idempotency-Key"] == "idemp-unit-1"
        assert request.headers["Content-Type"] == "application/json"
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "gpt-4o-mini"
        assert len(body["messages"]) == 2
        return httpx.Response(
            status_code=200,
            json=openai_response_payload,
            headers={"x-request-id": "req-openai-trace-999"},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_transport_handler))
    adapter = OpenAIProviderAdapter(
        api_key="sk-test-key-1234567890",
        client=mock_client,
    )

    assert await adapter.health_check() is True
    assert adapter.provider_name == "openai"
    assert adapter.is_mock is False

    response = await adapter.generate(sample_request)
    assert response.request_id == "req-unit-test-1"
    assert response.provider == "openai"
    assert response.model == "gpt-4o-mini"
    assert response.text_content == "Bonjour"
    assert response.finish_reason == "stop"
    assert response.usage.input_tokens == 18
    assert response.usage.output_tokens == 3
    assert response.usage.total_tokens == 21
    assert response.provider_request_id == "req-openai-trace-999"
    assert response.http_status == 200
    assert response.is_mock is False
    assert response.latency_ms >= 0

    await adapter.close()
    await mock_client.aclose()


@pytest.mark.anyio
async def test_openai_adapter_401_authentication_error(sample_request: ProviderRequest):
    """Verify HTTP 401 returns ProviderAuthenticationError and redacts raw secrets."""

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=401,
            json={
                "error": {
                    "message": "Incorrect API key provided: sk-test-secret-key-12345",
                    "type": "invalid_request_error",
                    "code": "invalid_api_key",
                }
            },
            headers={"x-request-id": "req-401-trace"},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_transport_handler))
    adapter = OpenAIProviderAdapter(api_key="sk-test-secret-key-12345", client=mock_client)

    with pytest.raises(ProviderAuthenticationError) as exc_info:
        await adapter.generate(sample_request)

    err = exc_info.value
    assert err.category == ProviderErrorCategory.AUTHENTICATION_ERROR
    assert err.provider == "openai"
    assert err.is_retryable is False
    assert err.provider_request_id == "req-401-trace"
    # Verify secret is not printed in plain text
    assert "sk-test-secret-key-12345" not in err.message

    await adapter.close()
    await mock_client.aclose()


@pytest.mark.anyio
async def test_openai_adapter_403_authorization_error(sample_request: ProviderRequest):
    """Verify HTTP 403 returns ProviderAuthorizationError."""

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=403,
            json={"error": {"message": "Country or territory not supported"}},
            headers={"x-request-id": "req-403-trace"},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_transport_handler))
    adapter = OpenAIProviderAdapter(api_key="sk-test-key-1234567890", client=mock_client)

    with pytest.raises(ProviderAuthorizationError) as exc_info:
        await adapter.generate(sample_request)

    assert exc_info.value.category == ProviderErrorCategory.AUTHORIZATION_ERROR
    assert exc_info.value.is_retryable is False

    await adapter.close()
    await mock_client.aclose()


@pytest.mark.anyio
async def test_openai_adapter_429_rate_limit_with_retry_after(sample_request: ProviderRequest):
    """Verify HTTP 429 returns ProviderRateLimitError and parses Retry-After header."""

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=429,
            json={"error": {"message": "Rate limit reached for requests per min"}},
            headers={"retry-after": "5", "x-request-id": "req-429-trace"},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_transport_handler))
    adapter = OpenAIProviderAdapter(api_key="sk-test-key-1234567890", client=mock_client)

    with pytest.raises(ProviderRateLimitError) as exc_info:
        await adapter.generate(sample_request)

    err = exc_info.value
    assert err.category == ProviderErrorCategory.RATE_LIMITED
    assert err.is_retryable is True
    assert err.retry_after_seconds == 5.0
    assert err.provider_request_id == "req-429-trace"

    await adapter.close()
    await mock_client.aclose()


@pytest.mark.anyio
async def test_openai_adapter_500_unavailable_error(sample_request: ProviderRequest):
    """Verify HTTP 500 / 503 returns ProviderUnavailableError."""

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=503,
            json={"error": {"message": "The server is currently overloaded."}},
            headers={"x-request-id": "req-503-trace"},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_transport_handler))
    adapter = OpenAIProviderAdapter(api_key="sk-test-key-1234567890", client=mock_client)

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await adapter.generate(sample_request)

    err = exc_info.value
    assert err.category == ProviderErrorCategory.PROVIDER_UNAVAILABLE
    assert err.is_retryable is True
    assert err.http_status == 503

    await adapter.close()
    await mock_client.aclose()


@pytest.mark.anyio
async def test_openai_adapter_504_ambiguous_timeout(sample_request: ProviderRequest):
    """Verify HTTP 504 returns ProviderAmbiguousTimeoutError preventing duplicate billing."""

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=504,
            text="Gateway Timeout",
            headers={"x-request-id": "req-504-trace"},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_transport_handler))
    adapter = OpenAIProviderAdapter(api_key="sk-test-key-1234567890", client=mock_client)

    with pytest.raises(ProviderAmbiguousTimeoutError) as exc_info:
        await adapter.generate(sample_request)

    err = exc_info.value
    assert err.category == ProviderErrorCategory.AMBIGUOUS_TIMEOUT
    # Disallowed from automatic retry without explicit override
    assert err.is_retryable is False

    await adapter.close()
    await mock_client.aclose()


@pytest.mark.anyio
async def test_openai_adapter_network_timeouts(sample_request: ProviderRequest):
    """Verify connection and read timeouts map to correct error categories."""

    # 1. ConnectTimeout -> ProviderTimeoutError
    def connect_timeout_handler(request: httpx.Request):
        raise httpx.ConnectTimeout("Failed to connect")

    client_conn = httpx.AsyncClient(transport=httpx.MockTransport(connect_timeout_handler))
    adapter_conn = OpenAIProviderAdapter(api_key="sk-test-key-1234567890", client=client_conn)

    with pytest.raises(ProviderTimeoutError) as exc_1:
        await adapter_conn.generate(sample_request)
    assert exc_1.value.category == ProviderErrorCategory.REQUEST_TIMEOUT
    assert exc_1.value.is_retryable is True
    await client_conn.aclose()

    # 2. ReadTimeout -> ProviderAmbiguousTimeoutError
    def read_timeout_handler(request: httpx.Request):
        raise httpx.ReadTimeout("Read timed out after request transmission")

    client_read = httpx.AsyncClient(transport=httpx.MockTransport(read_timeout_handler))
    adapter_read = OpenAIProviderAdapter(api_key="sk-test-key-1234567890", client=client_read)

    with pytest.raises(ProviderAmbiguousTimeoutError) as exc_2:
        await adapter_read.generate(sample_request)
    assert exc_2.value.category == ProviderErrorCategory.AMBIGUOUS_TIMEOUT
    assert exc_2.value.is_retryable is False
    await client_read.aclose()


@pytest.mark.anyio
async def test_openai_adapter_resilient_retry_integration(sample_request: ProviderRequest):
    """Verify OpenAIProviderAdapter integrates with ResilientHttpClient retry orchestration."""
    call_count = 0

    def mock_transport_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First attempt fails with 429
            return httpx.Response(
                status_code=429,
                json={"error": {"message": "Rate limited"}},
                headers={"retry-after": "0.01", "x-request-id": "req-trace-retry"},
            )
        # Second attempt succeeds
        return httpx.Response(
            status_code=200,
            json={
                "id": "chatcmpl-retry-success",
                "object": "chat.completion",
                "choices": [
                    {"index": 0, "message": {"content": "Success!"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
            headers={"x-request-id": "req-trace-retry-2"},
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_transport_handler))
    adapter = OpenAIProviderAdapter(api_key="sk-test-key-1234567890", client=mock_client)

    telemetry_logs: list[AttemptTelemetry] = []

    async def _on_attempt(t: AttemptTelemetry):
        telemetry_logs.append(t)

    async def _noop_sleep(_):
        pass

    resilient_client = ResilientHttpClient(
        retry_config=RetryConfig(max_retries=2, base_delay_seconds=0.01),
        sleep_fn=_noop_sleep,
    )

    async def _invoke(_c: Any):
        return await adapter.generate(sample_request)

    response, attempts = await resilient_client.execute_request_with_retries(
        provider="openai",
        model="gpt-4o-mini",
        request_func=_invoke,
        on_attempt_completed=_on_attempt,
    )

    assert response.text_content == "Success!"
    assert len(telemetry_logs) == 2
    assert telemetry_logs[0].status == "FAILED"
    assert telemetry_logs[0].error_category == "RATE_LIMITED"
    assert telemetry_logs[1].status == "SUCCESS"
    assert telemetry_logs[1].input_tokens == 10

    await mock_client.aclose()


@pytest.mark.anyio
@pytest.mark.skipif(
    "OPENAI_API_KEY" not in os.environ or not os.environ.get("OPENAI_API_KEY", "").strip(),
    reason="Live OpenAI smoke test requires OPENAI_API_KEY in environment",
)
async def test_openai_adapter_live_smoke():
    """Optional live smoke test executing a minimal query against OpenAI API if key is present."""
    adapter = OpenAIProviderAdapter()
    req = ProviderRequest(
        request_id="req-live-smoke",
        model="gpt-4o-mini",
        messages=[ProviderMessage(role="user", content="Respond with exactly 'PONG'.")],
        temperature=0.0,
        max_tokens=10,
    )
    resp = await adapter.generate(req)
    assert resp.provider == "openai"
    assert resp.status == 200
    assert "PONG" in resp.text_content.upper()
    assert resp.usage.total_tokens > 0
    await adapter.close()
