"""Resilient HTTP Client with full-jitter exponential backoff, Retry-After support, and ambiguous outcome protection."""

import asyncio
import email.utils
import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.core.provider.exceptions import (
    ProviderAmbiguousTimeoutError,
    ProviderAuthenticationError,
    ProviderAuthorizationError,
    ProviderBadRequestError,
    ProviderConnectionError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUnknownError,
)
from app.core.provider.redaction import (
    redact_sensitive_headers,
    sanitize_for_persistence,
)


class TimeoutConfig(BaseModel):
    """Explicit network timeout thresholds in seconds."""

    connect_timeout_seconds: float = Field(default=5.0, ge=0.1, le=60.0)
    read_timeout_seconds: float = Field(default=30.0, ge=0.1, le=300.0)
    write_timeout_seconds: float = Field(default=10.0, ge=0.1, le=60.0)
    overall_timeout_seconds: float = Field(default=60.0, ge=1.0, le=600.0)

    def to_httpx_timeout(self) -> httpx.Timeout:
        return httpx.Timeout(
            timeout=self.overall_timeout_seconds,
            connect=self.connect_timeout_seconds,
            read=self.read_timeout_seconds,
            write=self.write_timeout_seconds,
        )


class RetryConfig(BaseModel):
    """Explicit retry and exponential backoff configuration."""

    max_retries: int = Field(default=3, ge=0, le=5)
    base_delay_seconds: float = Field(default=1.0, ge=0.01, le=10.0)
    max_delay_seconds: float = Field(default=60.0, ge=1.0, le=300.0)
    jitter: bool = Field(
        default=True,
        description="Apply Full Jitter algorithm: Uniform(0, min(max_delay, base * 2^attempt))",
    )
    respect_retry_after: bool = Field(
        default=True, description="Honor HTTP Retry-After headers from providers"
    )
    allow_ambiguous_retries: bool = Field(
        default=False,
        description="CRITICAL: Set to True only with explicit user override. False prevents duplicate billing on ambiguous network drops.",
    )


class AttemptTelemetry(BaseModel):
    """Detailed audit telemetry for an individual network invocation attempt."""

    attempt_number: int
    started_at: datetime
    completed_at: datetime
    latency_ms: int
    status: str
    http_status: int | None = None
    error_category: str | None = None
    error_message: str | None = None
    is_retryable: bool = False
    is_ambiguous: bool = False
    provider_request_id: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    actual_cost_usd: Decimal = Decimal("0.000000")
    request_headers: dict[str, str] = Field(default_factory=dict)
    request_payload: Any = None
    response_payload: Any = None


def compute_jittered_backoff(
    attempt: int, config: RetryConfig, retry_after: float | None = None
) -> float:
    """Compute wait duration according to Full Jitter Exponential Backoff or Retry-After."""
    if retry_after is not None and retry_after > 0:
        return min(retry_after, config.max_delay_seconds)

    raw_delay = min(config.max_delay_seconds, config.base_delay_seconds * (2 ** (attempt - 1)))
    if config.jitter:
        return random.uniform(0.0, raw_delay)
    return raw_delay


def parse_retry_after(header_val: str | None, max_delay: float) -> float | None:
    """Parse HTTP Retry-After header as integer seconds or RFC 2822 date."""
    if not header_val or not header_val.strip():
        return None

    stripped = header_val.strip()
    try:
        # Numeric seconds format
        secs = float(stripped)
        return min(max(0.0, secs), max_delay)
    except ValueError:
        pass

    try:
        # HTTP Date format (e.g., Wed, 21 Oct 2026 07:28:00 GMT)
        target_date = email.utils.parsedate_to_datetime(stripped)
        now = datetime.now(UTC)
        diff = (target_date - now).total_seconds()
        return min(max(0.0, diff), max_delay)
    except Exception:
        return None


class ResilientHttpClient:
    """Reusable, cancellation-safe HTTP client with bounded retries and ambiguous drop detection."""

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        timeout_config: TimeoutConfig | None = None,
        retry_config: RetryConfig | None = None,
        sleep_fn: Callable[[float], Any] | None = None,
    ) -> None:
        self.timeout_config = timeout_config or TimeoutConfig()
        self.retry_config = retry_config or RetryConfig()
        self._external_client = client is not None
        self._client = client or httpx.AsyncClient(timeout=self.timeout_config.to_httpx_timeout())
        # Injectable sleep for zero-delay deterministic testing
        self._sleep_fn = sleep_fn or asyncio.sleep

    async def close(self) -> None:
        """Release underlying HTTP client if internally managed."""
        if not self._external_client:
            await self._client.aclose()

    async def __aenter__(self) -> "ResilientHttpClient":
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.close()

    def normalize_httpx_error(
        self,
        exc: Exception,
        provider: str,
        model: str | None = None,
        request_headers_sent: bool = False,
    ) -> ProviderError:
        """Translate raw network or HTTPX exceptions into typed ProviderError."""
        if isinstance(exc, ProviderError):
            return exc

        if isinstance(exc, httpx.ConnectTimeout):
            return ProviderTimeoutError(
                message=f"Connection timeout to {provider} before transmission: {exc}",
                provider=provider,
                model=model,
            )
        elif isinstance(exc, httpx.ReadTimeout):
            # Read timeout occurs AFTER headers and payload were written to wire
            return ProviderAmbiguousTimeoutError(
                message=f"Read timeout after request transmission to {provider}. Provider may have received and billed request.",
                provider=provider,
                model=model,
            )
        elif isinstance(exc, httpx.ConnectError):
            return ProviderConnectionError(
                message=f"Connection failure before transmission to {provider}: {exc}",
                provider=provider,
                model=model,
            )
        elif isinstance(exc, httpx.HTTPStatusError):
            status = exc.response.status_code
            text_preview = exc.response.text[:500] if exc.response.text else ""
            req_id = exc.response.headers.get("x-request-id") or exc.response.headers.get(
                "request-id"
            )

            if status == 401:
                return ProviderAuthenticationError(
                    message=f"Authentication rejected by {provider} (HTTP 401): {text_preview}",
                    provider=provider,
                    model=model,
                    provider_request_id=req_id,
                )
            elif status == 403:
                return ProviderAuthorizationError(
                    message=f"Authorization rejected by {provider} (HTTP 403): {text_preview}",
                    provider=provider,
                    model=model,
                    provider_request_id=req_id,
                )
            elif status in (400, 422):
                return ProviderBadRequestError(
                    message=f"Bad request sent to {provider} (HTTP {status}): {text_preview}",
                    provider=provider,
                    model=model,
                    provider_request_id=req_id,
                )
            elif status == 429:
                retry_header = exc.response.headers.get("retry-after")
                retry_after = parse_retry_after(retry_header, self.retry_config.max_delay_seconds)
                return ProviderRateLimitError(
                    message=f"Rate limit exceeded on {provider} (HTTP 429): {text_preview}",
                    provider=provider,
                    model=model,
                    retry_after_seconds=retry_after,
                    provider_request_id=req_id,
                )
            elif status in (500, 502, 503, 529):
                return ProviderUnavailableError(
                    message=f"{provider} service unavailable (HTTP {status}): {text_preview}",
                    provider=provider,
                    model=model,
                    http_status=status,
                    provider_request_id=req_id,
                )
            elif status == 504:
                return ProviderAmbiguousTimeoutError(
                    message=f"Gateway timeout from {provider} (HTTP 504). Generation state ambiguous.",
                    provider=provider,
                    model=model,
                    http_status=504,
                    provider_request_id=req_id,
                )
            else:
                return ProviderUnknownError(
                    message=f"Unexpected HTTP {status} from {provider}: {text_preview}",
                    provider=provider,
                    model=model,
                    http_status=status,
                    provider_request_id=req_id,
                )
        elif isinstance(exc, (httpx.NetworkError, httpx.ProtocolError)):
            if request_headers_sent:
                return ProviderAmbiguousTimeoutError(
                    message=f"Network connection dropped after transmission to {provider}: {exc}",
                    provider=provider,
                    model=model,
                )
            else:
                return ProviderConnectionError(
                    message=f"Network error before transmission to {provider}: {exc}",
                    provider=provider,
                    model=model,
                )

        return ProviderUnknownError(
            message=f"Unclassified provider failure on {provider}: {exc}",
            provider=provider,
            model=model,
        )

    async def execute_request_with_retries(
        self,
        provider: str,
        model: str,
        request_func: Callable[[httpx.AsyncClient], Any],
        sanitized_headers: dict[str, str] | None = None,
        sanitized_payload: Any = None,
        on_attempt_completed: Callable[[AttemptTelemetry], Any] | None = None,
    ) -> tuple[Any, list[AttemptTelemetry]]:
        """Execute request callable with bounded retries, full-jitter backoff, and attempt telemetry recording."""
        telemetry_list: list[AttemptTelemetry] = []
        max_attempts = self.retry_config.max_retries + 1

        for attempt in range(1, max_attempts + 1):
            t_start = time.perf_counter()
            dt_start = datetime.now(UTC)
            headers_sent = False

            try:
                # Wrap with overall timeout
                headers_sent = True
                result = await request_func(self._client)
                t_end = time.perf_counter()
                dt_end = datetime.now(UTC)
                lat_ms = int((t_end - t_start) * 1000)

                # Successful attempt telemetry
                prov_req_id = None
                http_st = 200
                if hasattr(result, "headers"):
                    prov_req_id = result.headers.get("x-request-id") or result.headers.get(
                        "request-id"
                    )
                if hasattr(result, "status_code"):
                    http_st = result.status_code
                if hasattr(result, "provider_request_id") and getattr(
                    result, "provider_request_id", None
                ):
                    prov_req_id = result.provider_request_id
                if hasattr(result, "http_status") and getattr(result, "http_status", None):
                    http_st = result.http_status

                inp_tokens = 0
                out_tokens = 0
                if hasattr(result, "usage") and result.usage:
                    inp_tokens = getattr(result.usage, "input_tokens", 0)
                    out_tokens = getattr(result.usage, "output_tokens", 0)

                telemetry = AttemptTelemetry(
                    attempt_number=attempt,
                    started_at=dt_start,
                    completed_at=dt_end,
                    latency_ms=lat_ms,
                    status="SUCCESS",
                    http_status=http_st,
                    is_retryable=False,
                    is_ambiguous=False,
                    provider_request_id=prov_req_id,
                    input_tokens=inp_tokens,
                    output_tokens=out_tokens,
                    request_headers=redact_sensitive_headers(sanitized_headers or {}),
                    request_payload=sanitize_for_persistence(sanitized_payload),
                )
                telemetry_list.append(telemetry)
                if on_attempt_completed:
                    await self._invoke_callback(on_attempt_completed, telemetry)

                return result, telemetry_list

            except Exception as e:
                # Cooperative cancellation must never be caught as retryable error
                if isinstance(e, asyncio.CancelledError):
                    raise

                t_end = time.perf_counter()
                dt_end = datetime.now(UTC)
                lat_ms = int((t_end - t_start) * 1000)

                prov_err = self.normalize_httpx_error(
                    e,
                    provider=provider,
                    model=model,
                    request_headers_sent=headers_sent,
                )

                # Record failed attempt telemetry
                telemetry = AttemptTelemetry(
                    attempt_number=attempt,
                    started_at=dt_start,
                    completed_at=dt_end,
                    latency_ms=lat_ms,
                    status="FAILED" if not prov_err.is_ambiguous else "AMBIGUOUS",
                    http_status=prov_err.http_status,
                    error_category=prov_err.category.value,
                    error_message=prov_err.message,
                    is_retryable=prov_err.is_retryable,
                    is_ambiguous=prov_err.is_ambiguous,
                    provider_request_id=prov_err.provider_request_id,
                    request_headers=redact_sensitive_headers(sanitized_headers or {}),
                    request_payload=sanitize_for_persistence(sanitized_payload),
                )
                telemetry_list.append(telemetry)
                if on_attempt_completed:
                    await self._invoke_callback(on_attempt_completed, telemetry)

                # Evaluate retry eligibility
                is_last_attempt = attempt >= max_attempts

                # Ambiguous outcomes MUST NOT be retried unless explicitly opted in
                can_retry = prov_err.is_retryable or (
                    prov_err.is_ambiguous and self.retry_config.allow_ambiguous_retries
                )
                if not can_retry or is_last_attempt:
                    raise prov_err from e

                # Compute wait duration
                retry_after_val = (
                    prov_err.retry_after_seconds if self.retry_config.respect_retry_after else None
                )
                backoff_wait = compute_jittered_backoff(
                    attempt, self.retry_config, retry_after=retry_after_val
                )

                # Sleep asynchronously before next attempt
                await self._sleep_fn(backoff_wait)

        # Fallback if loop finishes unexpectedly
        raise ProviderUnknownError(
            "Exhausted maximum retry budget.", provider=provider, model=model
        )

    async def _invoke_callback(
        self, cb: Callable[[AttemptTelemetry], Any], telemetry: AttemptTelemetry
    ) -> None:
        """Safely invoke attempt callback whether synchronous or asynchronous."""
        try:
            res = cb(telemetry)
            if asyncio.iscoroutine(res):
                await res
        except Exception:
            pass
