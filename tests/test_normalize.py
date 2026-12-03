from __future__ import annotations

from decimal import Decimal

import pytest

from models_pricing.core.normalize import (
    modality_list,
    normalize_model_id,
    normalize_price_per_1m_tokens,
    parse_amount,
    parse_reasoning_efforts,
    parse_token_count,
)


def test_parse_amount_handles_currency_prefixes() -> None:
    assert parse_amount("$1.25") == Decimal("1.25")
    assert parse_amount("USD 0.50 / 1M tokens") == Decimal("0.50")


def test_normalize_price_per_1m_tokens() -> None:
    assert normalize_price_per_1m_tokens(Decimal("0.001"), "per token") == Decimal("1000.000")
    assert normalize_price_per_1m_tokens(Decimal("0.50"), "per 1K tokens") == Decimal("500.00")
    assert normalize_price_per_1m_tokens(Decimal("2"), "per 1M tokens") == Decimal("2")


def test_normalize_model_id() -> None:
    assert normalize_model_id("GPT-4.1 mini") == "gpt-4-1-mini"


def test_parse_token_count() -> None:
    assert parse_token_count("1,048,576") == 1048576
    assert parse_token_count("200K") == 200000
    assert parse_token_count("200k") == 200000
    assert parse_token_count("1M") == 1000000
    assert parse_token_count("1.5M") == 1500000
    assert parse_token_count("384K tokens") == 384000
    assert parse_token_count("500,000 tokens") == 500000


@pytest.mark.parametrize("text", ["", "-", "unlimited", "1.5", "200 KB", "1.0001K"])
def test_parse_token_count_rejects_invalid_text(text: str) -> None:
    with pytest.raises(ValueError):
        parse_token_count(text)


def test_modality_list_orders_and_deduplicates() -> None:
    assert modality_list(["pdf", "image", "text", "image"]) == ["text", "image", "pdf"]


def test_parse_reasoning_efforts_orders_levels() -> None:
    assert parse_reasoning_efforts(["max", "low", "none", "xhigh"]) == ["none", "low", "xhigh", "max"]
    assert parse_reasoning_efforts([]) == []


@pytest.mark.parametrize("values", [["low", "ultra"], ["Low"], ["low", "low"], ["default"]])
def test_parse_reasoning_efforts_rejects_invalid_values(values: list[str]) -> None:
    with pytest.raises(ValueError):
        parse_reasoning_efforts(values)
