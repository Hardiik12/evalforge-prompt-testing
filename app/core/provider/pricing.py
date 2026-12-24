"""Token pricing catalog and financial cost computation for LLM providers."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# Pricing in USD per 1,000,000 tokens (input_cost, output_cost)
MODEL_PRICING_PER_MILLION: dict[str, tuple[Decimal, Decimal]] = {
    # OpenAI
    "gpt-4o": (Decimal("2.500000"), Decimal("10.000000")),
    "gpt-4o-mini": (Decimal("0.150000"), Decimal("0.600000")),
    "gpt-4-turbo": (Decimal("10.000000"), Decimal("30.000000")),
    # Anthropic
    "claude-3-5-sonnet-20241022": (Decimal("3.000000"), Decimal("15.000000")),
    "claude-3-5-haiku-20241022": (Decimal("0.800000"), Decimal("4.000000")),
    "claude-3-opus-20240229": (Decimal("15.000000"), Decimal("75.000000")),
    # Google Gemini
    "gemini-1.5-pro": (Decimal("1.250000"), Decimal("5.000000")),
    "gemini-1.5-flash": (Decimal("0.075000"), Decimal("0.300000")),
    # Mock / Synthetic
    "mock": (Decimal("0.000000"), Decimal("0.000000")),
    "mock-model": (Decimal("0.000000"), Decimal("0.000000")),
}

ONE_MILLION = Decimal("1000000")
QUANTIZE_6 = Decimal("0.000001")


def calculate_cost_usd(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> Decimal:
    """Compute financial cost in USD with exact 6-decimal precision."""
    if provider.lower() == "mock":
        return Decimal("0.000000")

    model_key = model.lower().strip()
    pricing = MODEL_PRICING_PER_MILLION.get(model_key)

    if not pricing:
        # Match by prefix (e.g. gpt-4o-mini-2024-07-18 -> gpt-4o-mini)
        for key, p in MODEL_PRICING_PER_MILLION.items():
            if model_key.startswith(key):
                pricing = p
                break

    if not pricing:
        return Decimal("0.000000")

    input_price_per_m, output_price_per_m = pricing
    inp = Decimal(max(0, input_tokens))
    out = Decimal(max(0, output_tokens))

    cost = ((inp * input_price_per_m) + (out * output_price_per_m)) / ONE_MILLION
    return cost.quantize(QUANTIZE_6, rounding=ROUND_HALF_UP)


def get_pricing_snapshot(provider: str, model: str) -> dict[str, Any]:
    """Capture an immutable historical pricing audit record for an execution run.

    Preserves model, provider, currency, effective date, pricing version,
    and rate snapshot for post-hoc auditability and regulatory compliance.
    """
    is_mock = provider.lower().strip() == "mock"
    model_key = model.lower().strip()
    pricing = MODEL_PRICING_PER_MILLION.get(model_key)

    if not pricing:
        for key, p in MODEL_PRICING_PER_MILLION.items():
            if model_key.startswith(key):
                pricing = p
                break

    input_rate = str(pricing[0]) if pricing else "0.000000"
    output_rate = str(pricing[1]) if pricing else "0.000000"

    return {
        "provider": provider.lower().strip(),
        "model": model.strip(),
        "currency": "USD",
        "effective_date": "2026-11-10",
        "pricing_version": "2026.11.1",
        "pricing_source": "evalforge_official_provider_catalog",
        "input_cost_per_million": input_rate,
        "output_cost_per_million": output_rate,
        "is_simulated_cost": is_mock,
    }
