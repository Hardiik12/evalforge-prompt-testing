"""Core provider abstraction, resilient network client, and error taxonomy."""

from app.core.provider.base import LLMProviderAdapter
from app.core.provider.exceptions import (
    ProviderAmbiguousTimeoutError,
    ProviderAuthenticationError,
    ProviderAuthorizationError,
    ProviderBadRequestError,
    ProviderConnectionError,
    ProviderContentFilteredError,
    ProviderError,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUnknownError,
)
from app.core.provider.http_client import (
    AttemptTelemetry,
    ResilientHttpClient,
    RetryConfig,
    TimeoutConfig,
    compute_jittered_backoff,
    parse_retry_after,
)
from app.core.provider.mock_adapter import MockProviderAdapter, MockRule
from app.core.provider.openai_adapter import OpenAIProviderAdapter
from app.core.provider.pricing import calculate_cost_usd, get_pricing_snapshot
from app.core.provider.redaction import (
    redact_payload,
    redact_sensitive_headers,
    redact_text,
    sanitize_for_persistence,
)
from app.core.provider.types import (
    ProviderErrorCategory,
    ProviderMessage,
    ProviderRequest,
    ProviderResponse,
    ProviderUsage,
)

__all__ = [
    "LLMProviderAdapter",
    "ProviderRequest",
    "ProviderResponse",
    "ProviderUsage",
    "ProviderMessage",
    "ProviderErrorCategory",
    "ProviderError",
    "ProviderAuthenticationError",
    "ProviderAuthorizationError",
    "ProviderBadRequestError",
    "ProviderRateLimitError",
    "ProviderUnavailableError",
    "ProviderTimeoutError",
    "ProviderAmbiguousTimeoutError",
    "ProviderConnectionError",
    "ProviderContentFilteredError",
    "ProviderInvalidResponseError",
    "ProviderUnknownError",
    "MockProviderAdapter",
    "MockRule",
    "OpenAIProviderAdapter",
    "ResilientHttpClient",
    "RetryConfig",
    "TimeoutConfig",
    "AttemptTelemetry",
    "compute_jittered_backoff",
    "parse_retry_after",
    "calculate_cost_usd",
    "get_pricing_snapshot",
    "redact_payload",
    "redact_sensitive_headers",
    "redact_text",
    "sanitize_for_persistence",
]
