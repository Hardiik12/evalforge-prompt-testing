"""Tests for vendor-independent provider schemas, request fingerprints, and error taxonomy."""

import pytest
from pydantic import ValidationError

from app.core.provider.exceptions import (
    ProviderAmbiguousTimeoutError,
    ProviderAuthenticationError,
    ProviderAuthorizationError,
    ProviderBadRequestError,
    ProviderConnectionError,
    ProviderContentFilteredError,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUnknownError,
)
from app.core.provider.pricing import calculate_cost_usd
from app.core.provider.types import (
    ProviderErrorCategory,
    ProviderMessage,
    ProviderRequest,
    ProviderResponse,
    ProviderUsage,
)


def test_provider_message_validation():
    """Verify ProviderMessage validation and role assignment."""
    msg = ProviderMessage(role="user", content="Translate this text")
    assert msg.role == "user"
    assert msg.content == "Translate this text"

    with pytest.raises(ValidationError):
        ProviderMessage(role=None, content="test")


def test_provider_request_fingerprint_determinism():
    """Verify deterministic SHA-256 fingerprint generation."""
    req1 = ProviderRequest(
        request_id="req-001",
        model="gpt-4o",
        messages=[
            ProviderMessage(role="system", content="You are a helpful assistant."),
            ProviderMessage(role="user", content="Hello world"),
        ],
        temperature=0.7,
        top_p=0.9,
        max_tokens=1000,
        seed=42,
        stop_sequences=["STOP", "END"],
    )

    req2 = ProviderRequest(
        request_id="req-002-different-id",  # Request ID must NOT affect fingerprint
        model="gpt-4o",
        messages=[
            ProviderMessage(role="system", content="You are a helpful assistant."),
            ProviderMessage(role="user", content="Hello world"),
        ],
        temperature=0.7,
        top_p=0.9,
        max_tokens=1000,
        seed=42,
        stop_sequences=["END", "STOP"],  # Order should be normalized
    )

    fp1 = req1.compute_fingerprint()
    fp2 = req2.compute_fingerprint()

    assert fp1 == fp2
    assert len(fp1) == 64  # SHA-256 hex digest length fits in String(64)


def test_provider_request_fingerprint_sensitivity():
    """Verify fingerprint changes when semantic parameters vary."""
    base_req = ProviderRequest(
        request_id="req-base",
        model="gpt-4o",
        messages=[ProviderMessage(role="user", content="Hello")],
        temperature=0.0,
    )
    base_fp = base_req.compute_fingerprint()

    # Temperature change
    diff_temp = base_req.model_copy(update={"temperature": 0.5})
    assert diff_temp.compute_fingerprint() != base_fp

    # Model change
    diff_model = base_req.model_copy(update={"model": "gpt-4o-mini"})
    assert diff_model.compute_fingerprint() != base_fp

    # Message change
    diff_msg = base_req.model_copy(
        update={"messages": [ProviderMessage(role="user", content="Hello!")]}
    )
    assert diff_msg.compute_fingerprint() != base_fp


def test_provider_usage_and_response_schemas():
    """Verify usage token calculation and response instantiation."""
    usage = ProviderUsage.from_counts(input_tokens=150, output_tokens=75)
    assert usage.input_tokens == 150
    assert usage.output_tokens == 75
    assert usage.total_tokens == 225

    resp = ProviderResponse(
        request_id="req-123",
        provider="mock",
        model="mock-model",
        text_content="Completion text",
        finish_reason="stop",
        latency_ms=120,
        usage=usage,
        provider_request_id="mock-123",
        http_status=200,
        is_mock=True,
    )
    assert resp.is_mock is True
    assert resp.usage.total_tokens == 225
    assert resp.http_status == 200


def test_provider_error_taxonomy_coverage():
    """Verify all 11 error categories and their default retry and ambiguity attributes."""
    expected_categories = {
        ProviderErrorCategory.AUTHENTICATION_ERROR: (ProviderAuthenticationError, False, False),
        ProviderErrorCategory.AUTHORIZATION_ERROR: (ProviderAuthorizationError, False, False),
        ProviderErrorCategory.INVALID_REQUEST: (ProviderBadRequestError, False, False),
        ProviderErrorCategory.RATE_LIMITED: (ProviderRateLimitError, True, False),
        ProviderErrorCategory.PROVIDER_UNAVAILABLE: (ProviderUnavailableError, True, False),
        ProviderErrorCategory.REQUEST_TIMEOUT: (ProviderTimeoutError, True, False),
        ProviderErrorCategory.AMBIGUOUS_TIMEOUT: (ProviderAmbiguousTimeoutError, False, True),
        ProviderErrorCategory.CONNECTION_ERROR: (ProviderConnectionError, True, False),
        ProviderErrorCategory.CONTENT_FILTERED: (ProviderContentFilteredError, False, False),
        ProviderErrorCategory.INVALID_RESPONSE: (ProviderInvalidResponseError, False, False),
        ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR: (ProviderUnknownError, False, False),
    }

    for category, (exc_cls, exp_retry, exp_ambiguous) in expected_categories.items():
        err = exc_cls(message="Test error message", provider="test-prov")
        assert err.category == category
        assert err.is_retryable is exp_retry, f"{category} retryable expected {exp_retry}"
        assert err.is_ambiguous is exp_ambiguous, f"{category} ambiguous expected {exp_ambiguous}"
        d = err.to_dict()
        assert d["category"] == category.value
        assert d["is_retryable"] == exp_retry
        assert d["is_ambiguous"] == exp_ambiguous


def test_pricing_catalog_cost_calculation():
    """Verify deterministic token pricing calculation."""
    # Mock is always free
    assert calculate_cost_usd("mock", "mock-model", 1000000, 1000000) == 0

    # gpt-4o: $2.50 input / 1M, $10.00 output / 1M
    cost_4o = calculate_cost_usd("openai", "gpt-4o", 1000000, 1000000)
    assert cost_4o == pytest.approx(12.50, rel=1e-5)

    # gpt-4o-mini: $0.15 input / 1M, $0.60 output / 1M
    cost_mini = calculate_cost_usd("openai", "gpt-4o-mini", 1000, 1000)
    # (1000*0.15 + 1000*0.60)/1000000 = 0.000750
    assert str(cost_mini) == "0.000750"
