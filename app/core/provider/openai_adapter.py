"""OpenAI LLM Provider Adapter with typed error classification, attempt telemetry, and token normalization."""

import json
import os
import time
from typing import Any

import httpx

from app.core.logging import logger
from app.core.provider.base import LLMProviderAdapter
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
from app.core.provider.http_client import TimeoutConfig, parse_retry_after
from app.core.provider.redaction import redact_text
from app.core.provider.types import (
    ProviderRequest,
    ProviderResponse,
    ProviderUsage,
)


class OpenAIProviderAdapter(LLMProviderAdapter):
    """Production adapter for OpenAI chat completions API."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_config: TimeoutConfig | None = None,
    ) -> None:
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY", "").strip()
        self.base_url = (
            base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.timeout_config = timeout_config or TimeoutConfig()
        self._external_client = client is not None
        self._client = client or httpx.AsyncClient(timeout=self.timeout_config.to_httpx_timeout())

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def is_mock(self) -> bool:
        return False

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Execute an asynchronous chat completion request against OpenAI."""
        # 1. Credential Check
        if not self._api_key or not self._api_key.strip():
            raise ProviderAuthenticationError(
                message="OPENAI_API_KEY environment variable or adapter configuration is missing or empty.",
                provider="openai",
                model=request.model,
            )

        # 2. Build Request Payload
        payload: dict[str, Any] = {
            "model": request.model.strip(),
            "messages": [
                {"role": m.role.strip().lower(), "content": m.content} for m in request.messages
            ],
            "temperature": float(request.temperature),
            "top_p": float(request.top_p),
            "max_tokens": int(request.max_tokens),
        }
        if request.seed is not None:
            payload["seed"] = request.seed
        if request.stop_sequences:
            payload["stop"] = request.stop_sequences
        if request.extra_params:
            payload.update(request.extra_params)

        headers: dict[str, str] = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if request.idempotency_key:
            headers["Idempotency-Key"] = request.idempotency_key

        url = f"{self.base_url}/chat/completions"
        timeout_val = request.timeout_seconds or self.timeout_config.overall_timeout_seconds
        headers_sent = False
        t_start = time.perf_counter()

        try:
            headers_sent = True
            response = await self._client.post(
                url,
                json=payload,
                headers=headers,
                timeout=timeout_val,
            )
            t_end = time.perf_counter()
            lat_ms = int((t_end - t_start) * 1000)

            # Check status code and raise appropriate domain error if unsuccessful
            if response.status_code != 200:
                self._handle_http_error(response, request.model)

            # 3. Parse Normalized Response
            data = response.json()
            choices = data.get("choices", [])
            if not choices:
                raise ProviderUnknownError(
                    message="OpenAI returned 200 OK but payload contains empty choices array.",
                    provider="openai",
                    model=request.model,
                    http_status=200,
                )

            choice = choices[0]
            message = choice.get("message", {})
            text_content = message.get("content") or ""
            finish_reason = choice.get("finish_reason") or "stop"

            usage_data = data.get("usage") or {}
            input_tokens = usage_data.get("prompt_tokens", 0)
            output_tokens = usage_data.get("completion_tokens", 0)
            usage = ProviderUsage.from_counts(input_tokens, output_tokens)

            prov_req_id = response.headers.get("x-request-id") or data.get("id")
            raw_preview = redact_text(text_content[:200]) if text_content else None

            return ProviderResponse(
                request_id=request.request_id,
                provider="openai",
                model=request.model,
                text_content=text_content,
                finish_reason=finish_reason,
                latency_ms=lat_ms,
                usage=usage,
                provider_request_id=prov_req_id,
                http_status=response.status_code,
                raw_response_preview=raw_preview,
                is_mock=False,
            )

        except ProviderError:
            raise
        except httpx.ConnectTimeout as e:
            raise ProviderTimeoutError(
                message=f"Connection timeout to OpenAI before transmission: {e}",
                provider="openai",
                model=request.model,
            ) from e
        except httpx.ReadTimeout as e:
            raise ProviderAmbiguousTimeoutError(
                message=f"Read timeout after request transmission to OpenAI. Provider may have received and billed request: {e}",
                provider="openai",
                model=request.model,
            ) from e
        except httpx.ConnectError as e:
            raise ProviderConnectionError(
                message=f"Connection failure before transmission to OpenAI: {e}",
                provider="openai",
                model=request.model,
            ) from e
        except (httpx.NetworkError, httpx.ProtocolError) as e:
            if headers_sent:
                raise ProviderAmbiguousTimeoutError(
                    message=f"Network drop after transmission to OpenAI: {e}",
                    provider="openai",
                    model=request.model,
                ) from e
            else:
                raise ProviderConnectionError(
                    message=f"Network error before transmission to OpenAI: {e}",
                    provider="openai",
                    model=request.model,
                ) from e
        except json.JSONDecodeError as e:
            raise ProviderUnknownError(
                message=f"OpenAI returned non-JSON response payload: {e}",
                provider="openai",
                model=request.model,
            ) from e
        except Exception as e:
            logger.error(f"Unexpected error communicating with OpenAI: {e}", exc_info=True)
            raise ProviderUnknownError(
                message=f"Unexpected error during OpenAI generation: {e}",
                provider="openai",
                model=request.model,
            ) from e

    def _handle_http_error(self, response: httpx.Response, model: str) -> None:
        """Translate OpenAI non-200 HTTP responses into typed ProviderError instances."""
        status = response.status_code
        req_id = response.headers.get("x-request-id")
        text_preview = redact_text(response.text[:500]) if response.text else ""

        try:
            err_json = response.json()
            error_obj = err_json.get("error", {})
            raw_msg = str(error_obj.get("message") or text_preview)
            error_code = error_obj.get("code")
        except Exception:
            raw_msg = text_preview
            error_code = None

        error_message = redact_text(raw_msg)
        if self._api_key:
            error_message = error_message.replace(self._api_key, "[REDACTED_API_KEY]")

        if status == 401:
            raise ProviderAuthenticationError(
                message=f"OpenAI authentication failed (HTTP 401): {error_message}",
                provider="openai",
                model=model,
                provider_request_id=req_id,
            )
        elif status == 403:
            raise ProviderAuthorizationError(
                message=f"OpenAI authorization denied (HTTP 403): {error_message}",
                provider="openai",
                model=model,
                provider_request_id=req_id,
            )
        elif status == 429:
            retry_header = response.headers.get("retry-after")
            retry_after = parse_retry_after(retry_header, max_delay=300.0)
            raise ProviderRateLimitError(
                message=f"OpenAI rate limit exceeded (HTTP 429): {error_message}",
                provider="openai",
                model=model,
                retry_after_seconds=retry_after,
                provider_request_id=req_id,
            )
        elif status in (500, 502, 503, 529):
            raise ProviderUnavailableError(
                message=f"OpenAI service unavailable (HTTP {status}): {error_message}",
                provider="openai",
                model=model,
                http_status=status,
                provider_request_id=req_id,
            )
        elif status == 504:
            raise ProviderAmbiguousTimeoutError(
                message=f"OpenAI gateway timeout (HTTP 504). Generation state ambiguous: {error_message}",
                provider="openai",
                model=model,
                http_status=504,
                provider_request_id=req_id,
            )
        elif status in (400, 422):
            raise ProviderBadRequestError(
                message=f"OpenAI bad request (HTTP {status}): {error_message} [code={error_code}]",
                provider="openai",
                model=model,
                provider_request_id=req_id,
            )
        else:
            raise ProviderUnknownError(
                message=f"OpenAI returned unhandled HTTP {status}: {error_message}",
                provider="openai",
                model=model,
                http_status=status,
                provider_request_id=req_id,
            )

    async def health_check(self) -> bool:
        """Check if OpenAI credentials are configured without making a paid network call."""
        if not self._api_key or not self._api_key.strip():
            return False
        return len(self._api_key.strip()) >= 10

    async def close(self) -> None:
        """Release underlying HTTP client."""
        if not self._external_client:
            await self._client.aclose()
