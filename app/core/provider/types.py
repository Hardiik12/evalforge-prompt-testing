"""Vendor-neutral LLM provider data types and schemas."""

import hashlib
import json
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ProviderErrorCategory(StrEnum):
    """Explicit, standardized taxonomy of provider failure modes."""

    AUTHENTICATION_ERROR = "AUTHENTICATION_ERROR"
    AUTHORIZATION_ERROR = "AUTHORIZATION_ERROR"
    INVALID_REQUEST = "INVALID_REQUEST"
    RATE_LIMITED = "RATE_LIMITED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    REQUEST_TIMEOUT = "REQUEST_TIMEOUT"
    AMBIGUOUS_TIMEOUT = "AMBIGUOUS_TIMEOUT"
    CONNECTION_ERROR = "CONNECTION_ERROR"
    CONTENT_FILTERED = "CONTENT_FILTERED"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    UNKNOWN_PROVIDER_ERROR = "UNKNOWN_PROVIDER_ERROR"


class ProviderMessage(BaseModel):
    """Normalized message representation for conversational prompts."""

    role: str = Field(..., description="Role: system, user, or assistant")
    content: str = Field(..., description="Rendered text content")


class ProviderRequest(BaseModel):
    """Vendor-neutral LLM generation request."""

    request_id: str = Field(
        ..., description="Unique tracking identifier for this request invocation"
    )
    model: str = Field(
        ..., description="Target model identifier (e.g., gpt-4o, claude-3-5-sonnet, mock-model)"
    )
    messages: list[ProviderMessage] = Field(
        ..., description="Ordered list of conversation messages"
    )
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    top_p: float = Field(default=1.0, ge=0.0, le=1.0)
    max_tokens: int = Field(default=1024, ge=1, le=32768)
    seed: int | None = Field(default=None, description="Deterministic seed where supported")
    stop_sequences: list[str] = Field(default_factory=list)
    timeout_seconds: float = Field(default=30.0, ge=0.1, le=300.0)
    idempotency_key: str | None = Field(default=None, description="Idempotency token")
    extra_params: dict[str, Any] = Field(default_factory=dict)

    def compute_fingerprint(self) -> str:
        """Compute deterministic SHA-256 digest of semantic request payload (excluding transient fields)."""
        canonical_payload = {
            "model": self.model.strip(),
            "messages": [
                {"role": m.role.strip().lower(), "content": m.content} for m in self.messages
            ],
            "temperature": float(self.temperature),
            "top_p": float(self.top_p),
            "max_tokens": int(self.max_tokens),
            "seed": self.seed,
            "stop_sequences": sorted(self.stop_sequences),
        }
        canonical_json = json.dumps(
            canonical_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
        return digest


class ProviderUsage(BaseModel):
    """Normalized token accounting for a single provider interaction."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)

    @classmethod
    def from_counts(cls, input_tokens: int = 0, output_tokens: int = 0) -> "ProviderUsage":
        inp = max(0, input_tokens)
        out = max(0, output_tokens)
        return cls(input_tokens=inp, output_tokens=out, total_tokens=inp + out)


class ProviderResponse(BaseModel):
    """Vendor-neutral LLM generation response."""

    request_id: str
    provider: str
    model: str
    text_content: str
    finish_reason: str = Field(default="stop", description="stop, length, content_filter, or error")
    latency_ms: int = Field(
        ..., ge=0, description="Total elapsed round-trip network time in milliseconds"
    )
    usage: ProviderUsage
    provider_request_id: str | None = Field(
        default=None, description="Vendor tracking ID (e.g., x-request-id)"
    )
    http_status: int = Field(default=200, ge=100, le=599)
    raw_response_preview: str | None = Field(
        default=None, description="Sanitized, secret-free preview of raw response"
    )
    is_mock: bool = Field(default=False)
