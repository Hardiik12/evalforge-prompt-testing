"""Abstract base class for vendor-independent LLM provider adapters."""

from abc import ABC, abstractmethod

from app.core.provider.types import ProviderRequest, ProviderResponse


class LLMProviderAdapter(ABC):
    """Vendor-neutral asynchronous adapter contract for LLM providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return canonical provider name (e.g., 'mock', 'openai', 'anthropic')."""
        pass

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """Return True if this adapter is an in-memory/synthetic mock, False for live networks."""
        pass

    @abstractmethod
    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Execute an asynchronous generation request and return normalized ProviderResponse."""
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Check provider connectivity and credential status."""
        pass

    async def close(self) -> None:
        """Release underlying HTTP clients or network resources."""
        # Default no-op implementation for stateless adapters
        return None
