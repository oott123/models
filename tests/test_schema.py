from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from models_pricing.core.schema import FlatPrice, PriceSet, PriceTier, TieredPrice


def test_price_set_outputs_all_six_price_kinds() -> None:
    payload = PriceSet(input=None).model_dump(mode="json")

    assert payload == {
        "input": None,
        "output": None,
        "cache_read": None,
        "cache_write": None,
        "cache_write_long": None,
        "implicit_cache_read": None,
    }


def test_flat_price_accepts_decimal() -> None:
    price = FlatPrice(
        price=Decimal("1.25"),
        source_url="https://example.com",
        source_retrieved_at=datetime.now(UTC),
        source_effective_date=None,
        source_text="$1.25 / 1M input tokens",
    )

    assert price.price == Decimal("1.25")


def test_tiered_price_rejects_overlapping_tiers() -> None:
    with pytest.raises(ValidationError):
        TieredPrice(
            source_url="https://example.com",
            source_retrieved_at=datetime.now(UTC),
            source_effective_date=None,
            source_text="tiered",
            tiers=[
                PriceTier(min_input_tokens=0, max_input_tokens=200000, price=Decimal("1")),
                PriceTier(min_input_tokens=200000, max_input_tokens=None, price=Decimal("2")),
            ],
        )
