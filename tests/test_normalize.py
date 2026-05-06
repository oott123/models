from __future__ import annotations

from decimal import Decimal

from models_pricing.core.normalize import normalize_model_id, normalize_price_per_1m_tokens, parse_amount


def test_parse_amount_handles_currency_prefixes() -> None:
    assert parse_amount("$1.25") == Decimal("1.25")
    assert parse_amount("USD 0.50 / 1M tokens") == Decimal("0.50")


def test_normalize_price_per_1m_tokens() -> None:
    assert normalize_price_per_1m_tokens(Decimal("0.001"), "per token") == Decimal("1000.000")
    assert normalize_price_per_1m_tokens(Decimal("0.50"), "per 1K tokens") == Decimal("500.00")
    assert normalize_price_per_1m_tokens(Decimal("2"), "per 1M tokens") == Decimal("2")


def test_normalize_model_id() -> None:
    assert normalize_model_id("GPT-4.1 mini") == "gpt-4-1-mini"
