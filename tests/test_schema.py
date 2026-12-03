from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from models_pricing.core.schema import FlatPrice, ModelLimits, ModelPricing, PriceSet, PriceTier, TieredPrice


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


@pytest.mark.parametrize("value", [0, -1])
def test_model_limits_reject_non_positive_values(value: int) -> None:
    with pytest.raises(ValidationError):
        ModelLimits(context_tokens=value)
    with pytest.raises(ValidationError):
        ModelLimits(max_input_tokens=value)
    with pytest.raises(ValidationError):
        ModelLimits(max_output_tokens=value)


def test_model_pricing_accepts_ordered_input_modalities() -> None:
    model = ModelPricing(
        id="m",
        name="M",
        currency="USD",
        prices=PriceSet(),
        input_modalities=["text", "image", "video", "audio", "pdf"],
    )
    assert model.input_modalities == ["text", "image", "video", "audio", "pdf"]
    assert model.limits == ModelLimits()


@pytest.mark.parametrize(
    "value",
    [[], ["text", "text"], ["image", "text"], ["text", "file"]],
)
def test_model_pricing_rejects_invalid_input_modalities(value: list[str]) -> None:
    with pytest.raises(ValidationError):
        ModelPricing(id="m", name="M", currency="USD", prices=PriceSet(), input_modalities=value)


@pytest.mark.parametrize("value", [[], ["none", "low", "high"], ["instant", "low", "medium", "high"]])
def test_model_pricing_accepts_ordered_reasoning_efforts(value: list[str]) -> None:
    model = ModelPricing(id="m", name="M", currency="USD", prices=PriceSet(), reasoning_efforts=value)
    assert model.reasoning_efforts == value
    assert model.default_reasoning_effort is None


@pytest.mark.parametrize("value", [["low", "low"], ["high", "low"], ["low", "ultra"], ["default"]])
def test_model_pricing_rejects_invalid_reasoning_efforts(value: list[str]) -> None:
    with pytest.raises(ValidationError):
        ModelPricing(id="m", name="M", currency="USD", prices=PriceSet(), reasoning_efforts=value)


def test_model_pricing_accepts_default_reasoning_effort_in_list() -> None:
    model = ModelPricing(
        id="m",
        name="M",
        currency="USD",
        prices=PriceSet(),
        reasoning_efforts=["low", "medium", "high"],
        default_reasoning_effort="medium",
    )
    assert model.default_reasoning_effort == "medium"


@pytest.mark.parametrize("efforts", [None, [], ["low", "high"]])
def test_model_pricing_rejects_default_reasoning_effort_outside_list(efforts: list[str] | None) -> None:
    with pytest.raises(ValidationError):
        ModelPricing(
            id="m",
            name="M",
            currency="USD",
            prices=PriceSet(),
            reasoning_efforts=efforts,
            default_reasoning_effort="medium",
        )
