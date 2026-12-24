"""Tests for ResilientHttpClient, retry limits, full-jitter backoff, and Retry-After parsing."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.core.provider.exceptions import (
    ProviderAuthenticationError,
    ProviderBadRequestError,
    ProviderErrorCategory,
    ProviderUnavailableError,
)
from app.core.provider.http_client import (
    ResilientHttpClient,
    RetryConfig,
    compute_jittered_backoff,
    parse_retry_after,
)


@pytest.mark.anyio
async def test_client_success_no_retries():
    """Verify single successful request records 1 telemetry entry and returns result."""
    recorded_telemetry = []

    async def mock_call(client):
        return {"output": "hello"}

    client = ResilientHttpClient(retry_config=RetryConfig(max_retries=3))
    res, telemetry_list = await client.execute_request_with_retries(
        provider="mock",
        model="test-model",
        request_func=mock_call,
        on_attempt_completed=lambda t: recorded_telemetry.append(t),
    )

    assert res == {"output": "hello"}
    assert len(telemetry_list) == 1
    assert telemetry_list[0].attempt_number == 1
    assert telemetry_list[0].status == "SUCCESS"
    assert len(recorded_telemetry) == 1


@pytest.mark.anyio
async def test_client_transient_retry_and_recovery():
    """Verify recovery after 2 transient failures within retry budget."""
    attempt_count = 0
    sleeps = []

    async def fake_sleep(duration):
        sleeps.append(duration)

    async def failing_then_succeeding_call(client):
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count < 3:
            # Simulate 503 HTTPStatusError
            request = httpx.Request("POST", "http://testserver/v1/chat")
            response = httpx.Response(503, text="Service Unavailable", request=request)
            raise httpx.HTTPStatusError("503", request=request, response=response)
        return {"recovered": True}

    client = ResilientHttpClient(
        retry_config=RetryConfig(max_retries=3, base_delay_seconds=1.0),
        sleep_fn=fake_sleep,
    )

    res, telemetry_list = await client.execute_request_with_retries(
        provider="test-provider",
        model="test-model",
        request_func=failing_then_succeeding_call,
    )

    assert res == {"recovered": True}
    assert len(telemetry_list) == 3
    assert telemetry_list[0].status == "FAILED"
    assert telemetry_list[0].attempt_number == 1
    assert telemetry_list[1].status == "FAILED"
    assert telemetry_list[1].attempt_number == 2
    assert telemetry_list[2].status == "SUCCESS"
    assert telemetry_list[2].attempt_number == 3
    # Slept twice between the 3 attempts
    assert len(sleeps) == 2


@pytest.mark.anyio
async def test_client_exceeds_max_retries():
    """Verify that failing beyond max_retries raises typed error and halts."""
    sleeps = []

    async def fake_sleep(duration):
        sleeps.append(duration)

    async def always_failing_call(client):
        request = httpx.Request("POST", "http://testserver/v1/chat")
        response = httpx.Response(500, text="Internal Server Error", request=request)
        raise httpx.HTTPStatusError("500", request=request, response=response)

    # max_retries = 2 means total 3 attempts (1 initial + 2 retries)
    client = ResilientHttpClient(
        retry_config=RetryConfig(max_retries=2, base_delay_seconds=0.5),
        sleep_fn=fake_sleep,
    )

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await client.execute_request_with_retries(
            provider="test-provider",
            model="test-model",
            request_func=always_failing_call,
        )

    assert exc_info.value.category == ProviderErrorCategory.PROVIDER_UNAVAILABLE
    assert exc_info.value.http_status == 500
    assert len(sleeps) == 2


@pytest.mark.anyio
async def test_client_non_retryable_error_aborts_immediately():
    """Verify authentication (401) and bad request (400) abort on attempt 1 without retries."""
    sleeps = []

    async def fake_sleep(duration):
        sleeps.append(duration)

    async def auth_failing_call(client):
        request = httpx.Request("POST", "http://testserver/v1/chat")
        response = httpx.Response(401, text="Unauthorized: invalid api key", request=request)
        raise httpx.HTTPStatusError("401", request=request, response=response)

    client = ResilientHttpClient(
        retry_config=RetryConfig(max_retries=3),
        sleep_fn=fake_sleep,
    )

    with pytest.raises(ProviderAuthenticationError):
        await client.execute_request_with_retries(
            provider="test-provider",
            model="test-model",
            request_func=auth_failing_call,
        )

    assert len(sleeps) == 0  # Zero retries, zero delay


@pytest.mark.anyio
async def test_client_bad_request_aborts_immediately():
    """Verify 400 Bad Request aborts immediately without retrying."""

    async def bad_req_call(client):
        request = httpx.Request("POST", "http://testserver/v1/chat")
        response = httpx.Response(
            400, text="Bad Request: max_tokens exceeds window", request=request
        )
        raise httpx.HTTPStatusError("400", request=request, response=response)

    client = ResilientHttpClient(retry_config=RetryConfig(max_retries=3))

    with pytest.raises(ProviderBadRequestError):
        await client.execute_request_with_retries(
            provider="test-provider",
            model="test-model",
            request_func=bad_req_call,
        )


def test_retry_after_header_parsing():
    """Verify parsing of numeric seconds and HTTP-date Retry-After values."""
    # Integer seconds
    assert parse_retry_after("15", max_delay=60.0) == 15.0
    assert parse_retry_after("120", max_delay=60.0) == 60.0  # Capped at max_delay

    # Empty / None
    assert parse_retry_after(None, max_delay=60.0) is None
    assert parse_retry_after("", max_delay=60.0) is None

    # HTTP Date in future
    future_date = datetime.now(UTC) + timedelta(seconds=20)
    rfc_date_str = future_date.strftime("%a, %d %b %Y %H:%M:%S GMT")
    parsed_diff = parse_retry_after(rfc_date_str, max_delay=60.0)
    assert parsed_diff is not None
    assert 18.0 <= parsed_diff <= 22.0


def test_jittered_backoff_bounds():
    """Verify full-jitter exponential backoff calculations."""
    config = RetryConfig(base_delay_seconds=1.0, max_delay_seconds=30.0, jitter=True)

    # With jitter, wait time is between 0 and raw_delay
    for attempt in range(1, 5):
        raw_cap = min(config.max_delay_seconds, config.base_delay_seconds * (2 ** (attempt - 1)))
        for _ in range(20):
            wait = compute_jittered_backoff(attempt, config)
            assert 0.0 <= wait <= raw_cap

    # Without jitter, wait time is deterministic
    no_jitter_config = RetryConfig(base_delay_seconds=1.0, max_delay_seconds=30.0, jitter=False)
    assert compute_jittered_backoff(1, no_jitter_config) == 1.0
    assert compute_jittered_backoff(2, no_jitter_config) == 2.0
    assert compute_jittered_backoff(3, no_jitter_config) == 4.0
    assert compute_jittered_backoff(4, no_jitter_config) == 8.0


@pytest.mark.anyio
async def test_client_cooperative_cancellation():
    """Verify asyncio.CancelledError is cleanly propagated without retry loop interference."""

    async def cancelling_call(client):
        raise asyncio.CancelledError("User aborted task.")

    client = ResilientHttpClient(retry_config=RetryConfig(max_retries=3))

    with pytest.raises(asyncio.CancelledError):
        await client.execute_request_with_retries(
            provider="test-provider",
            model="test-model",
            request_func=cancelling_call,
        )
