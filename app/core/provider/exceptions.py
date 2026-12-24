"""Structured provider exception taxonomy with retry and ambiguity classifications."""

from typing import Any

from app.core.provider.types import ProviderErrorCategory


class ProviderError(Exception):
    """Base class for all vendor-independent provider errors."""

    def __init__(
        self,
        message: str,
        category: ProviderErrorCategory,
        provider: str = "unknown",
        model: str | None = None,
        http_status: int | None = None,
        is_retryable: bool = False,
        is_ambiguous: bool = False,
        retry_after_seconds: float | None = None,
        provider_request_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.category = category
        self.provider = provider
        self.model = model
        self.http_status = http_status
        self.is_retryable = is_retryable
        self.is_ambiguous = is_ambiguous
        self.retry_after_seconds = retry_after_seconds
        self.provider_request_id = provider_request_id
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_type": self.__class__.__name__,
            "category": self.category.value,
            "message": self.message,
            "provider": self.provider,
            "model": self.model,
            "http_status": self.http_status,
            "is_retryable": self.is_retryable,
            "is_ambiguous": self.is_ambiguous,
            "retry_after_seconds": self.retry_after_seconds,
            "provider_request_id": self.provider_request_id,
            "details": self.details,
        }


class ProviderAuthenticationError(ProviderError):
    """Provider rejected credentials or API key is missing/invalid (HTTP 401)."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.AUTHENTICATION_ERROR,
            provider=provider,
            http_status=kwargs.pop("http_status", 401),
            is_retryable=False,
            is_ambiguous=False,
            **kwargs,
        )


class ProviderAuthorizationError(ProviderError):
    """Account lacks permission for target model or feature (HTTP 403)."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.AUTHORIZATION_ERROR,
            provider=provider,
            http_status=kwargs.pop("http_status", 403),
            is_retryable=False,
            is_ambiguous=False,
            **kwargs,
        )


class ProviderBadRequestError(ProviderError):
    """Malformed request payload, invalid parameters, or context window exceeded (HTTP 400/422)."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.INVALID_REQUEST,
            provider=provider,
            http_status=kwargs.pop("http_status", 400),
            is_retryable=False,
            is_ambiguous=False,
            **kwargs,
        )


class ProviderRateLimitError(ProviderError):
    """Rate limit or quota ceiling reached (HTTP 429). Potentially retryable with backoff."""

    def __init__(
        self,
        message: str,
        provider: str = "unknown",
        retry_after_seconds: float | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.RATE_LIMITED,
            provider=provider,
            http_status=kwargs.pop("http_status", 429),
            is_retryable=True,
            is_ambiguous=False,
            retry_after_seconds=retry_after_seconds,
            **kwargs,
        )


class ProviderUnavailableError(ProviderError):
    """Upstream service outage or overload (HTTP 500, 502, 503, 529). Retryable with backoff."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.PROVIDER_UNAVAILABLE,
            provider=provider,
            http_status=kwargs.pop("http_status", 503),
            is_retryable=True,
            is_ambiguous=False,
            **kwargs,
        )


class ProviderTimeoutError(ProviderError):
    """Network connection timeout before request bytes were transmitted. Safe to retry."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.REQUEST_TIMEOUT,
            provider=provider,
            http_status=kwargs.pop("http_status", 408),
            is_retryable=True,
            is_ambiguous=False,
            **kwargs,
        )


class ProviderAmbiguousTimeoutError(ProviderError):
    """Network failure or 504 Gateway Timeout occurring AFTER request transmission.

    CRITICAL: Never automatically retry ambiguous outcomes by default to prevent duplicate billing.
    """

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.AMBIGUOUS_TIMEOUT,
            provider=provider,
            http_status=kwargs.pop("http_status", 504),
            is_retryable=False,
            is_ambiguous=True,
            **kwargs,
        )


class ProviderConnectionError(ProviderError):
    """TCP connect, DNS resolution, or TLS handshake drop before request transmission. Safe to retry."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.CONNECTION_ERROR,
            provider=provider,
            http_status=None,
            is_retryable=True,
            is_ambiguous=False,
            **kwargs,
        )


class ProviderContentFilteredError(ProviderError):
    """Request or response blocked by provider safety/content moderation systems."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.CONTENT_FILTERED,
            provider=provider,
            http_status=kwargs.pop("http_status", 400),
            is_retryable=False,
            is_ambiguous=False,
            **kwargs,
        )


class ProviderInvalidResponseError(ProviderError):
    """Provider returned malformed, unparseable, or empty generation payload."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.INVALID_RESPONSE,
            provider=provider,
            http_status=kwargs.pop("http_status", 200),
            is_retryable=False,
            is_ambiguous=False,
            **kwargs,
        )


class ProviderUnknownError(ProviderError):
    """Unclassified or unexpected provider failure."""

    def __init__(self, message: str, provider: str = "unknown", **kwargs: Any) -> None:
        super().__init__(
            message=message,
            category=ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR,
            provider=provider,
            http_status=kwargs.pop("http_status", None),
            is_retryable=False,
            is_ambiguous=False,
            **kwargs,
        )
