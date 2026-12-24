"""Provider orchestration service and adapter factory."""

from collections.abc import Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.provider.base import LLMProviderAdapter
from app.core.provider.http_client import AttemptTelemetry
from app.core.provider.mock_adapter import MockProviderAdapter
from app.core.provider.openai_adapter import OpenAIProviderAdapter
from app.core.provider.pricing import calculate_cost_usd
from app.core.provider.redaction import redact_text
from app.db.models.execution import ProviderAttempt
from app.schemas.execution import ProviderAttemptCreate
from app.services.execution_service import ExecutionService


class ProviderAdapterFactory:
    """Registry and factory for instantiating LLM provider adapters."""

    def __init__(self) -> None:
        self._registry: dict[str, Callable[[dict[str, Any]], LLMProviderAdapter]] = {}
        # Pre-register built-in adapters
        self.register("mock", lambda cfg: MockProviderAdapter())
        self.register(
            "openai",
            lambda cfg: OpenAIProviderAdapter(
                api_key=cfg.get("api_key"),
                base_url=cfg.get("base_url"),
                client=cfg.get("client"),
            ),
        )

    def register(
        self, provider_name: str, factory_fn: Callable[[dict[str, Any]], LLMProviderAdapter]
    ) -> None:
        """Register an adapter factory for a provider name."""
        self._registry[provider_name.lower().strip()] = factory_fn

    def get_adapter(
        self, provider_name: str, config: dict[str, Any] | None = None
    ) -> LLMProviderAdapter:
        """Create and return an adapter instance for the specified provider."""
        key = provider_name.lower().strip()
        factory = self._registry.get(key)
        if not factory:
            raise ValueError(
                f"Unknown or unsupported LLM provider: '{provider_name}'. Registered providers: {sorted(self._registry.keys())}"
            )
        return factory(config or {})


default_provider_factory = ProviderAdapterFactory()


class ProviderService:
    """Domain service managing provider dispatch, telemetry recording, and persistence."""

    def __init__(
        self, session: AsyncSession, factory: ProviderAdapterFactory | None = None
    ) -> None:
        self.session = session
        self.factory = factory or default_provider_factory
        self.execution_service = ExecutionService(session)

    async def record_attempt_telemetry(
        self,
        case_result_id: str,
        telemetry: AttemptTelemetry,
        provider: str,
        model: str,
        request_fingerprint: str | None = None,
    ) -> ProviderAttempt:
        """Persist an independent ProviderAttempt record from invocation telemetry."""
        # Calculate actual cost if reliable token counts exist
        actual_cost = telemetry.actual_cost_usd
        if actual_cost == 0 and (telemetry.input_tokens > 0 or telemetry.output_tokens > 0):
            actual_cost = calculate_cost_usd(
                provider, model, telemetry.input_tokens, telemetry.output_tokens
            )

        # Sanitize error message and diagnostics
        sanitized_error = redact_text(telemetry.error_message) if telemetry.error_message else None

        create_dto = ProviderAttemptCreate(
            attempt_number=telemetry.attempt_number,
            provider=provider.strip().lower(),
            model=model.strip(),
            status=telemetry.status.upper(),
            request_fingerprint=request_fingerprint,
            provider_request_id=telemetry.provider_request_id,
            error_category=telemetry.error_category or sanitized_error,
            retryable=telemetry.is_retryable,
            ambiguous_outcome=telemetry.is_ambiguous,
            input_tokens=telemetry.input_tokens,
            output_tokens=telemetry.output_tokens,
            latency_ms=telemetry.latency_ms,
            actual_cost_usd=actual_cost,
        )

        return await self.execution_service.create_provider_attempt(case_result_id, create_dto)
