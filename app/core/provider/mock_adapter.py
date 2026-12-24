"""Deterministic in-memory Mock LLM Provider Adapter for testing and simulation."""

import asyncio

from pydantic import BaseModel, Field

from app.core.provider.base import LLMProviderAdapter
from app.core.provider.exceptions import (
    ProviderAmbiguousTimeoutError,
    ProviderAuthenticationError,
    ProviderBadRequestError,
    ProviderConnectionError,
    ProviderError,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.core.provider.types import (
    ProviderErrorCategory,
    ProviderRequest,
    ProviderResponse,
    ProviderUsage,
)


class MockRule(BaseModel):
    """Configurable fixture rule for deterministic mock response or failure injection."""

    match_text: str | None = Field(
        default=None, description="Substring match against last message content"
    )
    match_model: str | None = Field(default=None, description="Model identifier to match")
    response_text: str = Field(default="Mock synthetic completion output.")
    input_tokens: int = Field(default=15, ge=0)
    output_tokens: int = Field(default=8, ge=0)
    latency_ms: int = Field(default=15, ge=0)
    finish_reason: str = Field(default="stop")
    inject_error: str | None = Field(
        default=None,
        description="One of: 'AUTH', 'BAD_REQUEST', 'RATE_LIMIT', 'SERVER_ERROR', 'TIMEOUT', 'CONNECTION_ERROR', 'AMBIGUOUS_TIMEOUT', 'INVALID_RESPONSE'",
    )
    fail_attempts: int = Field(
        default=0,
        ge=0,
        description="Number of initial attempts to fail before succeeding. 0 means fail indefinitely.",
    )
    retry_after_seconds: float | None = Field(
        default=None, description="Simulated Retry-After header seconds"
    )


class MockProviderAdapter(LLMProviderAdapter):
    """Deterministic Mock Provider simulating successful responses, latency, and typed failures."""

    def __init__(
        self, rules: list[MockRule] | None = None, default_rule: MockRule | None = None
    ) -> None:
        self.rules = rules or []
        self.default_rule = default_rule or MockRule()
        # Track attempts per request_id to simulate transient failures (fail N times then succeed)
        self.attempt_counts: dict[str, int] = {}
        self.call_history: list[ProviderRequest] = []

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def is_mock(self) -> bool:
        return True

    def reset_state(self) -> None:
        """Clear invocation history and attempt counters."""
        self.attempt_counts.clear()
        self.call_history.clear()

    def _find_matching_rule(self, request: ProviderRequest) -> MockRule:
        """Match request against rules list based on model and message contents."""
        last_message_text = request.messages[-1].content if request.messages else ""

        for rule in self.rules:
            if rule.match_model and rule.match_model != request.model:
                continue
            if rule.match_text and rule.match_text not in last_message_text:
                continue
            return rule

        return self.default_rule

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Execute deterministic mock generation with optional failure injection."""
        self.call_history.append(request)
        current_attempt = self.attempt_counts.get(request.request_id, 0) + 1
        self.attempt_counts[request.request_id] = current_attempt

        rule = self._find_matching_rule(request)

        # Check simulated failure injection
        if rule.inject_error:
            should_fail = (rule.fail_attempts == 0) or (current_attempt <= rule.fail_attempts)
            if should_fail:
                self._raise_injected_error(rule.inject_error, rule, request, current_attempt)

        # Simulate synthetic latency if configured
        if rule.latency_ms > 0 and rule.latency_ms < 500:
            # Short yield or sleep for realism without slowing test runs
            await asyncio.sleep(0.001)

        usage = ProviderUsage.from_counts(rule.input_tokens, rule.output_tokens)
        return ProviderResponse(
            request_id=request.request_id,
            provider="mock",
            model=request.model,
            text_content=rule.response_text,
            finish_reason=rule.finish_reason,
            latency_ms=rule.latency_ms,
            usage=usage,
            provider_request_id=f"mock-req-{request.request_id[:8]}",
            http_status=200,
            raw_response_preview='{"mock": true, "finish_reason": "' + rule.finish_reason + '"}',
            is_mock=True,
        )

    def _raise_injected_error(
        self,
        error_type: str,
        rule: MockRule,
        request: ProviderRequest,
        attempt: int,
    ) -> None:
        """Raise typed ProviderError matching configuration."""
        err_upper = error_type.upper().strip()
        msg_prefix = f"Mock simulated failure ({err_upper}) on attempt {attempt}"

        if err_upper in ("AUTH", "AUTHENTICATION", "401"):
            raise ProviderAuthenticationError(
                message=f"{msg_prefix}: Invalid API key or credentials.",
                provider="mock",
                model=request.model,
                http_status=401,
            )
        elif err_upper in ("BAD_REQUEST", "INVALID_REQUEST", "400"):
            raise ProviderBadRequestError(
                message=f"{msg_prefix}: Malformed parameter payload.",
                provider="mock",
                model=request.model,
                http_status=400,
            )
        elif err_upper in ("RATE_LIMIT", "RATE_LIMITED", "429"):
            raise ProviderRateLimitError(
                message=f"{msg_prefix}: Token rate limit exceeded.",
                provider="mock",
                model=request.model,
                http_status=429,
                retry_after_seconds=rule.retry_after_seconds or 1.0,
            )
        elif err_upper in ("SERVER_ERROR", "PROVIDER_UNAVAILABLE", "500", "503"):
            raise ProviderUnavailableError(
                message=f"{msg_prefix}: Internal provider outage or overload.",
                provider="mock",
                model=request.model,
                http_status=503,
            )
        elif err_upper in ("TIMEOUT", "REQUEST_TIMEOUT", "408"):
            raise ProviderTimeoutError(
                message=f"{msg_prefix}: Pre-transmission socket connect timeout.",
                provider="mock",
                model=request.model,
                http_status=408,
            )
        elif err_upper in ("CONNECTION_ERROR", "CONNECT_ERROR"):
            raise ProviderConnectionError(
                message=f"{msg_prefix}: DNS resolution or TCP connection drop before transmission.",
                provider="mock",
                model=request.model,
            )
        elif err_upper in ("AMBIGUOUS_TIMEOUT", "AMBIGUOUS", "504"):
            raise ProviderAmbiguousTimeoutError(
                message=f"{msg_prefix}: Connection dropped after request body flushed. Outcome ambiguous.",
                provider="mock",
                model=request.model,
                http_status=504,
            )
        elif err_upper in ("INVALID_RESPONSE", "EMPTY_RESPONSE"):
            raise ProviderInvalidResponseError(
                message=f"{msg_prefix}: Truncated or empty JSON choices received.",
                provider="mock",
                model=request.model,
            )
        else:
            raise ProviderError(
                message=f"{msg_prefix}: Unclassified mock error.",
                category=ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR,
                provider="mock",
                model=request.model,
            )

    async def health_check(self) -> bool:
        """Deterministic mock health check."""
        return True
