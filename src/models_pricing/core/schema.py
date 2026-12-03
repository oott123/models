from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.2"
PRICE_KINDS = (
    "input",
    "output",
    "cache_read",
    "cache_write",
    "cache_write_long",
    "implicit_cache_read",
)

Currency = Annotated[str, Field(min_length=3, max_length=3)]
MODALITIES = ("text", "image", "video", "audio", "pdf")
Modality = Literal["text", "image", "video", "audio", "pdf"]
# Effort levels from shallowest to deepest thinking.
REASONING_EFFORTS = ("none", "instant", "minimal", "low", "medium", "high", "xhigh", "max")
ReasoningEffort = Literal["none", "instant", "minimal", "low", "medium", "high", "xhigh", "max"]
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
    min_input_tokens: int | None = Field(default=None, ge=0)
    max_input_tokens: int | None = None
    min_output_tokens: int | None = Field(default=None, ge=0)
    max_output_tokens: int | None = None
    price: Decimal

    @field_validator("price")
    @classmethod
    def price_must_be_non_negative(cls, value: Decimal) -> Decimal:
        if value < 0:
            raise ValueError("price must be non-negative")
        return value

    @model_validator(mode="after")
    def validate_bounds(self) -> PriceTier:
        if self.min_input_tokens is None and self.min_output_tokens is None:
            raise ValueError("tier must contain input or output token bounds")
        if self.max_input_tokens is not None and self.min_input_tokens is None:
            raise ValueError("max_input_tokens requires min_input_tokens")
        if self.max_input_tokens is not None and self.max_input_tokens < self.min_input_tokens:
            raise ValueError("max_input_tokens must be >= min_input_tokens")
        if self.max_output_tokens is not None and self.min_output_tokens is None:
            raise ValueError("max_output_tokens requires min_output_tokens")
        if self.max_output_tokens is not None and self.max_output_tokens < self.min_output_tokens:
            raise ValueError("max_output_tokens must be >= min_output_tokens")
        return self


class TieredPrice(SourceRef):
    type: Literal["tiered"] = "tiered"
    basis: Literal["input_tokens", "output_tokens", "input_output_tokens"] = "input_tokens"
    tiers: list[PriceTier]

    @model_validator(mode="after")
    def validate_tiers(self) -> TieredPrice:
        if not self.tiers:
            raise ValueError("tiered price must contain at least one tier")

        for index, tier in enumerate(self.tiers):
            if self.basis == "input_tokens" and tier.min_input_tokens is None:
                raise ValueError("input token tiers require min_input_tokens")
            if self.basis == "output_tokens" and tier.min_output_tokens is None:
                raise ValueError("output token tiers require min_output_tokens")
            for previous in self.tiers[:index]:
                if _tiers_overlap(previous, tier):
                    raise ValueError("tiers must be non-overlapping")
        return self


def _ranges_overlap(
    left_min: int | None,
    left_max: int | None,
    right_min: int | None,
    right_max: int | None,
) -> bool:
    left_min = left_min or 0
    right_min = right_min or 0
    return (left_max is None or right_min <= left_max) and (right_max is None or left_min <= right_max)


def _tiers_overlap(left: PriceTier, right: PriceTier) -> bool:
    return _ranges_overlap(
        left.min_input_tokens,
        left.max_input_tokens,
        right.min_input_tokens,
        right.max_input_tokens,
    ) and _ranges_overlap(
        left.min_output_tokens,
        left.max_output_tokens,
        right.min_output_tokens,
        right.max_output_tokens,
    )


Price = FlatPrice | TieredPrice


class PriceSet(PricingBaseModel):
    input: Price | None = None
    output: Price | None = None
    cache_read: Price | None = None
    cache_write: Price | None = None
    cache_write_long: Price | None = None
    implicit_cache_read: Price | None = None


class ModelLimits(PricingBaseModel):
    context_tokens: int | None = Field(default=None, gt=0)
    max_input_tokens: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)


class ModelPricing(PricingBaseModel):
    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    currency: Currency | None
    unit: Literal["per_1m_tokens"] = "per_1m_tokens"
    prices: PriceSet
    limits: ModelLimits = Field(default_factory=ModelLimits)
    input_modalities: list[Modality] | None = None
    # None means unknown; [] means the source states effort is not adjustable.
    reasoning_efforts: list[ReasoningEffort] | None = None
    default_reasoning_effort: ReasoningEffort | None = None
    metadata: dict[str, object] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else None

    @field_validator("input_modalities")
    @classmethod
    def validate_input_modalities(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if not value:
            raise ValueError("input_modalities must not be empty")
        if len(set(value)) != len(value):
            raise ValueError("input_modalities must not contain duplicates")
        if value != sorted(value, key=MODALITIES.index):
            raise ValueError(f"input_modalities must follow the order {MODALITIES}")
        return value

    @field_validator("reasoning_efforts")
    @classmethod
    def validate_reasoning_efforts(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if len(set(value)) != len(value):
            raise ValueError("reasoning_efforts must not contain duplicates")
        if value != sorted(value, key=REASONING_EFFORTS.index):
            raise ValueError(f"reasoning_efforts must follow the order {REASONING_EFFORTS}")
        return value

    @model_validator(mode="after")
    def validate_default_reasoning_effort(self) -> ModelPricing:
        if self.default_reasoning_effort is None:
            return self
        if not self.reasoning_efforts:
            raise ValueError("default_reasoning_effort requires non-empty reasoning_efforts")
        if self.default_reasoning_effort not in self.reasoning_efforts:
            raise ValueError("default_reasoning_effort must be one of reasoning_efforts")
        return self


class ProviderPricing(PricingBaseModel):
    id: str
    name: str
    homepage: str
    sources: list[PricingSource]
    models: list[ModelPricing]


class PricingExport(PricingBaseModel):
    schema_version: Literal["1.2"] = SCHEMA_VERSION
    generated_at: datetime
    providers: list[ProviderPricing]
