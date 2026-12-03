from __future__ import annotations

from decimal import Decimal
from typing import Any

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import map_modalities, optional_token_count, parse_reasoning_efforts
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelLimits,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    ReasoningEffort,
    TieredPrice,
)

MODELS_URL = "https://ai-gateway.vercel.sh/v1/models"
_PER_MILLION = Decimal("1000000")
_TOKEN_PRICE_KEYS = {
    "input": "input",
    "output": "output",
    "input_cache_read": "cache_read",
    "input_cache_write": "cache_write",
}
_MODALITIES = {"text": "text", "image": "image", "video": "video", "audio": "audio", "pdf": "pdf"}
_REASONING_OPTION_TYPES = {"effort", "toggle", "budget_tokens"}


class Plugin:
    provider_id = "vercel"
    provider_name = "Vercel AI Gateway"
    homepage = "https://vercel.com/ai/gateway"
    models_dev_providers: tuple[str, ...] = ("vercel",)
    sources = [
        PricingSource(url=MODELS_URL, description="Vercel AI Gateway models API"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_json(MODELS_URL, cache_key="vercel-ai-gateway-models")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        payload = document.json()
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        models = [
            model
            for row in rows
            if isinstance(row, dict)
            for model in [_model_from_row(row, document)]
            if model is not None
        ]

        return ProviderPricing(
            id=self.provider_id,
            name=self.provider_name,
            homepage=self.homepage,
            sources=[
                PricingSource(
                    url=source.url,
                    description=source.description,
                    retrieved_at=document.retrieved_at,
                )
                for source in self.sources
            ],
            models=models,
        )


def _model_from_row(row: dict[str, Any], document: RawDocument) -> ModelPricing | None:
    model_id = str(row.get("id") or "").strip()
    pricing = row.get("pricing")
    if not model_id or not isinstance(pricing, dict):
        return None

    prices = {
        target: _token_price(pricing, source, document)
        for source, target in _TOKEN_PRICE_KEYS.items()
    }
    if not any(prices.values()):
        return None

    metadata_keys = (
        "object",
        "created",
        "released",
        "owned_by",
        "description",
        "type",
        "tags",
    )
    other_pricing = {
        key: value
        for key, value in pricing.items()
        if key not in _TOKEN_PRICE_KEYS and not key.endswith("_tiers")
    }
    metadata = {key: row[key] for key in metadata_keys if row.get(key) is not None}
    metadata["source_model_id"] = model_id
    if other_pricing:
        metadata["source_other_pricing"] = other_pricing

    modalities = row.get("modalities")
    input_modalities = modalities.get("input") if isinstance(modalities, dict) else None

    return ModelPricing(
        id=model_id,
        name=str(row.get("name") or model_id),
        aliases=[],
        currency="USD",
        prices=PriceSet(
            input=prices["input"],
            output=prices["output"],
            cache_read=prices["cache_read"],
            cache_write=prices["cache_write"],
            cache_write_long=None,
            implicit_cache_read=None,
        ),
        limits=ModelLimits(
            context_tokens=optional_token_count(row.get("context_window")),
            max_output_tokens=optional_token_count(row.get("max_tokens")),
        ),
        input_modalities=map_modalities(input_modalities, _MODALITIES) if input_modalities else None,
        reasoning_efforts=_reasoning_efforts(row.get("reasoning_options")),
        metadata=metadata,
    )


def _reasoning_efforts(options: object) -> list[ReasoningEffort] | None:
    if options is None:
        return None
    if not isinstance(options, list) or not all(isinstance(option, dict) for option in options):
        raise ValueError(f"unexpected reasoning_options {options!r}")
    unknown = {option.get("type") for option in options} - _REASONING_OPTION_TYPES
    if unknown:
        raise ValueError(f"unknown reasoning option types {sorted(map(str, unknown))}")
    # Toggle and budget-only models think, but have no effort levels to pick.
    efforts = [option.get("values") for option in options if option["type"] == "effort"]
    if not efforts:
        return []
    if len(efforts) > 1 or not isinstance(efforts[0], list):
        raise ValueError(f"unexpected effort options {options!r}")
    return parse_reasoning_efforts(efforts[0])


def _token_price(
    pricing: dict[str, Any],
    key: str,
    document: RawDocument,
) -> FlatPrice | TieredPrice | None:
    raw_cost = pricing.get(key)
    if raw_cost is None:
        return None
    cost = _per_million(raw_cost)
    raw_tiers = pricing.get(f"{key}_tiers")
    if not isinstance(raw_tiers, list) or not raw_tiers:
        return FlatPrice(
            price=cost,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{key}: {raw_cost} USD / token",
        )

    tiers = _input_token_tiers(raw_tiers, default_cost=cost)
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{key}: Vercel input-token-based pricing tiers (max is exclusive)",
        basis="input_tokens",
        tiers=tiers,
    )


def _input_token_tiers(raw_tiers: list[Any], *, default_cost: Decimal) -> list[PriceTier]:
    tiers: list[PriceTier] = []
    for raw_tier in raw_tiers:
        if not isinstance(raw_tier, dict) or raw_tier.get("cost") is None:
            continue
        minimum = int(raw_tier.get("min", 0))
        exclusive_max = raw_tier.get("max")
        maximum = int(exclusive_max) - 1 if exclusive_max is not None else None
        tiers.append(
            PriceTier(
                min_input_tokens=minimum,
                max_input_tokens=maximum,
                price=_per_million(raw_tier["cost"]),
            )
        )

    if not tiers:
        raise ValueError("Vercel pricing tiers contain no usable entries")
    tiers.sort(key=lambda tier: tier.min_input_tokens or 0)
    first_minimum = tiers[0].min_input_tokens or 0
    if first_minimum > 0:
        tiers.insert(
            0,
            PriceTier(
                min_input_tokens=0,
                max_input_tokens=first_minimum - 1,
                price=default_cost,
            ),
        )
    return tiers


def _per_million(value: object) -> Decimal:
    return Decimal(str(value)) * _PER_MILLION
