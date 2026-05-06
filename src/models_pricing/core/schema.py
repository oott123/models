from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.0"
PRICE_KINDS = (
    "input",
    "output",
    "cache_read",
    "cache_write",
    "cache_write_long",
    "implicit_cache_read",
)

Currency = Annotated[str, Field(min_length=3, max_length=3)]
PriceKind = Literal[
    "input",
    "output",
    "cache_read",
    "cache_write",
    "cache_write_long",
    "implicit_cache_read",
]


class PricingBaseModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        use_enum_values=True,
    )


class PricingSource(PricingBaseModel):
    url: str
    description: str
    retrieved_at: datetime | None = None


class SourceRef(PricingBaseModel):
    source_url: str
    source_retrieved_at: datetime
    source_effective_date: str | None = None
    source_text: str


class FlatPrice(SourceRef):
    type: Literal["flat"] = "flat"
    price: Decimal

    @field_validator("price")
    @classmethod
    def price_must_be_non_negative(cls, value: Decimal) -> Decimal:
        if value < 0:
            raise ValueError("price must be non-negative")
        return value


class PriceTier(PricingBaseModel):
    min_input_tokens: int = Field(ge=0)
    max_input_tokens: int | None = None
    price: Decimal

    @field_validator("price")
    @classmethod
    def price_must_be_non_negative(cls, value: Decimal) -> Decimal:
        if value < 0:
            raise ValueError("price must be non-negative")
        return value

    @model_validator(mode="after")
    def validate_bounds(self) -> PriceTier:
        if self.max_input_tokens is not None and self.max_input_tokens < self.min_input_tokens:
            raise ValueError("max_input_tokens must be >= min_input_tokens")
        return self


class TieredPrice(SourceRef):
    type: Literal["tiered"] = "tiered"
    basis: Literal["input_tokens"] = "input_tokens"
    tiers: list[PriceTier]

    @model_validator(mode="after")
    def validate_tiers(self) -> TieredPrice:
        if not self.tiers:
            raise ValueError("tiered price must contain at least one tier")

        previous_max: int | None = None
        for index, tier in enumerate(self.tiers):
            if index and previous_max is None:
                raise ValueError("unbounded tier must be the last tier")
            if index and tier.min_input_tokens <= previous_max:
                raise ValueError("tiers must be ascending and non-overlapping")
            previous_max = tier.max_input_tokens
        return self


Price = FlatPrice | TieredPrice


class PriceSet(PricingBaseModel):
    input: Price | None = None
    output: Price | None = None
    cache_read: Price | None = None
    cache_write: Price | None = None
    cache_write_long: Price | None = None
    implicit_cache_read: Price | None = None


class ModelPricing(PricingBaseModel):
    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    currency: Currency | None
    unit: Literal["per_1m_tokens"] = "per_1m_tokens"
    prices: PriceSet
    metadata: dict[str, object] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else None


class ProviderPricing(PricingBaseModel):
    id: str
    name: str
    homepage: str
    sources: list[PricingSource]
    models: list[ModelPricing]


class PricingExport(PricingBaseModel):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    generated_at: datetime
    providers: list[ProviderPricing]
