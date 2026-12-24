# EvalForge Project 04 — Phase 3.0
## LLM Provider Abstraction & Interface Contract Specification

**Repository:** `evalforge-prompt-testing`  
**Port:** `8003`  
**Role:** Senior LLM Infrastructure Architect and Systems Integration Engineer  
**Status:** Architectural Specification & Design (Phase 3.0 — Design Only)  
**Date:** 2026-11-10  

---

## 1. Executive Summary

A core failure mode of modern evaluation frameworks is hardcoding vendor-specific client libraries (e.g. `openai.OpenAI()` or `anthropic.Anthropic()`) directly into the test execution loop. This introduces tight coupling, leaky error semantics, and inconsistent token accounting.

EvalForge Project 04 defines a **vendor-neutral, protocol-first Provider Abstraction Layer**. The execution runner interacts strictly with an abstract `LLMProviderAdapter` interface. Upstream provider formats (OpenAI Chat Completions, Anthropic Messages API, Google Gemini `generateContent`, and Local Ollama/vLLM endpoints) are normalized into uniform internal data structures.

---

## 2. Core Provider Interface Definition

The provider interface is defined in Python using `abc.ABC` and strict Pydantic v2 schemas.

```python
from abc import ABC, abstractmethod
from typing import Any
from pydantic import BaseModel, Field

class ProviderMessage(BaseModel):
    role: str = Field(..., description="Role: system, user, or assistant")
    content: str = Field(..., description="Rendered text message content")

class ProviderRequest(BaseModel):
    request_id: str = Field(..., description="Unique internal request UUID")
    model: str = Field(..., description="Target model identifier (e.g. gpt-4o-mini, claude-3-5-sonnet-20241022)")
    messages: list[ProviderMessage] = Field(..., description="Ordered list of conversation messages")
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    top_p: float = Field(default=1.0, ge=0.0, le=1.0)
    max_tokens: int = Field(default=1024, ge=1, le=32768)
    seed: int | None = Field(default=None, description="Deterministic seed where supported")
    stop_sequences: list[str] = Field(default_factory=list)
    timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)
    idempotency_key: str | None = Field(default=None, description="Provider-level idempotency token")
    extra_params: dict[str, Any] = Field(default_factory=dict)

class TokenUsage(BaseModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)

class ProviderResponse(BaseModel):
    request_id: str
    provider: str
    model: str
    text_content: str
    finish_reason: str = Field(..., description="stop, length, content_filter, or error")
    latency_ms: int = Field(..., description="Total elapsed round-trip network time in milliseconds")
    usage: TokenUsage
    provider_request_id: str | None = Field(default=None, description="Vendor-supplied request tracking ID (e.g. x-request-id)")
    raw_response_preview: str | None = Field(default=None, description="Sanitized preview of raw provider JSON")
    is_mock: bool = Field(default=False)

class LLMProviderAdapter(ABC):
    """Abstract interface defining the contract for all LLM providers in EvalForge."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the canonical provider identifier (e.g. mock, openai, anthropic, gemini)."""
        pass

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """True if this adapter is a mock/synthetic provider; False for live networks."""
        pass

    @abstractmethod
    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Execute an asynchronous generation request against the provider."""
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Check provider connectivity and credential validity."""
        pass
```

---

## 3. Structured Provider Error Taxonomy

Providers return a wide variety of HTTP status codes, error JSON schemas, and network dropouts. EvalForge classifies every failure into an explicit, typed error taxonomy:

```mermaid
classDiagram
    class ProviderError {
        +str message
        +str provider
        +str error_code
        +bool is_retryable
        +int http_status_code
    }
    class ProviderTimeoutError {
        +float timeout_seconds
    }
    class ProviderRateLimitError {
        +int retry_after_seconds
    }
    class ProviderAuthenticationError {
    }
    class ProviderBadRequestError {
        +dict details
    }
    class ProviderContextLengthExceededError {
        +int tokens_requested
        +int max_context_window
    }
    class ProviderServiceUnavailableError {
    }
    class ProviderAmbiguousOutcomeError {
        +bool headers_sent
    }

    ProviderError <|-- ProviderTimeoutError
    ProviderError <|-- ProviderRateLimitError
    ProviderError <|-- ProviderAuthenticationError
    ProviderError <|-- ProviderBadRequestError
    ProviderError <|-- ProviderContextLengthExceededError
    ProviderError <|-- ProviderServiceUnavailableError
    ProviderError <|-- ProviderAmbiguousOutcomeError
```

### 3.1 Error Classification Table

| Error Class | Typical Trigger | HTTP Status | Retryable? | Backoff Policy | Billing Risk |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `ProviderTimeoutError` | TCP connection timeout before handshake | None / 408 | **Yes** | Standard jittered exponential | Zero |
| `ProviderAmbiguousOutcomeError` | Connection dropped *after* HTTP request was transmitted or 504 Gateway Timeout | 504 / Drop | **No (Default)** | **Do NOT retry blindly** | **HIGH (Provider may bill)** |
| `ProviderRateLimitError` | Quota exceeded or token-per-minute ceiling | 429 | **Yes** | Honor `Retry-After` header or exponential | Zero |
| `ProviderServiceUnavailableError` | Upstream outage, 502 Bad Gateway, 503 Overloaded | 502, 503, 529 | **Yes** | Standard jittered exponential | Low |
| `ProviderAuthenticationError` | Expired API key, invalid permissions | 401, 403 | **No** | Immediate fail | Zero |
| `ProviderBadRequestError` | Unsupported parameter, malformed message | 400, 422 | **No** | Immediate fail | Zero |
| `ProviderContextLengthExceededError` | Prompt + MaxTokens > Context Window | 400 | **No** | Immediate fail | Zero |

---

## 4. Ambiguous Outcome Handling & Duplicate Billing Prevention

> [!IMPORTANT]
> An idempotency key sent to an external provider **does not guarantee** that the provider will prevent duplicate billing. For example, if a client experiences a TCP socket reset after sending a request to Anthropic or OpenAI, the provider may complete generation on their GPU cluster and bill the API key, even though the client never receives the response packets.

### Ambiguous Outcome Rules:
1. **Detection:** An outcome is classified as `ProviderAmbiguousOutcomeError` if:
   - The HTTP connection drops after HTTP request headers and body have been fully flushed to the socket.
   - The provider returns HTTP 504 Gateway Timeout or Cloudflare 524 A Timeout Occurred.
2. **Fail-Safe Policy:** By default, `retry_on_ambiguous` is set to `False`. The runner will **NOT** blindly re-issue the generation call.
3. **Audit Recording:** The `ProviderAttempt` record is marked with status `AMBIGUOUS_TIMEOUT`, `is_retryable = False`, and an explicit diagnostic flag `ambiguous_billing = True`.
4. **User Opt-In:** Only if the client explicitly specifies `allow_ambiguous_retries: true` in the execution configuration will the runner re-attempt the case, accepting the financial risk of double billing.

---

## 5. Mock Provider vs. Live Provider Architecture

EvalForge Project 04 maintains strict architectural segregation between **mock adapters** and **live network adapters**:

```mermaid
flowchart TD
    AdapterFactory["ProviderAdapterFactory"]
    AdapterFactory -->|provider == 'mock'| MockAdapter["MockProviderAdapter<br/>(Deterministic, In-Memory)"]
    AdapterFactory -->|provider == 'openai'| OpenAI["OpenAIAdapter (Live HTTPX)"]
    AdapterFactory -->|provider == 'anthropic'| Anthropic["AnthropicAdapter (Live HTTPX)"]
    AdapterFactory -->|provider == 'gemini'| Gemini["GeminiAdapter (Live HTTPX)"]

    subgraph MockCapabilities["Mock Simulation Modes"]
        M1["Fixed Canned Responses"]
        M2["Dynamic Template Echo"]
        M3["Simulated 429 RateLimit on Attempt 1"]
        M4["Simulated Socket Timeout"]
        M5["Configurable Synthetic Latency (ms)"]
    end
    MockAdapter --> MockCapabilities
```

### 5.1 The `MockProviderAdapter` Specification
The mock provider allows comprehensive unit, integration, and CI/CD testing with zero financial cost, zero network reliance, and 100% deterministic reproducibility.

- **Explicit Identifier:** The mock provider returns `is_mock = True` and sets `provider = "mock"`.
- **Configurable Fixtures:**
  ```json
  {
    "mock_rules": [
      {
        "match_variable": {"query": "test postgres"},
        "response_text": "PostgreSQL is a powerful relational database.",
        "input_tokens": 12,
        "output_tokens": 8,
        "latency_ms": 25
      },
      {
        "match_variable": {"query": "trigger error"},
        "inject_error": "RATE_LIMIT",
        "fail_attempts": 2
      }
    ]
  }
  ```
- **Integrity Rule:** Mock executions are permanently flagged in the `execution_runs` record (`provider = 'mock'`) and can never be misrepresented as production LLM benchmarks or certified results.

---

## 6. Zero-Leakage Credential Security Policy

1. **No Database Storage of Provider API Keys:** API keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`) must **never** be stored in the database, in `execution_runs.execution_config`, in `provider_attempts.raw_response_preview`, or in logs.
2. **Environment & Vault Resolution:** Provider adapters resolve credentials at runtime via environment variables or an authorized secrets manager.
3. **Redaction in Diagnostics:** All raw response previews and HTTP header logs are sanitized through the Project 04 `SecretScanner` before being persisted to `provider_attempts`. Any string matching known API key patterns or high-entropy tokens is replaced with `[REDACTED_API_KEY]`.

