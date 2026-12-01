from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import map_modalities, normalize_model_id, optional_token_count
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    Modality,
    ModelLimits,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    TieredPrice,
)

PRICING_URL = "https://zenmux.ai/api/frontend/model/listByFilter"
_UNBOUNDED_K_TOKENS = 1000000
_TOKEN_COMPONENT_CODES = {"promptKToken", "kTokens", "completionKToken"}
_NON_PRICING_COMPONENT_CODES = {"chargeUnit", "cacheType"}
# ZenMux calls document input "file"; it is mapped to the PDF modality.
_MODALITIES: dict[str, Modality] = {
    "text": "text",
    "image": "image",
    "video": "video",
    "audio": "audio",
    "file": "pdf",
}

_PRICE_KIND_BY_FEE_CODE = {
    "prompt": "input",
    "completion": "output",
    "input_cache_read": "cache_read",
    "input_cache_write": "cache_write",
    "input_cache_write_5_m": "cache_write",
    "input_cache_write_5_min": "cache_write",
    "input_cache_write_5m": "cache_write",
    "input_cache_write_1_h": "cache_write_long",
    "input_cache_write_1h": "cache_write_long",
}


class Plugin:
    provider_id = "zenmux"
    provider_name = "ZenMux"
    homepage = "https://zenmux.ai"
    models_dev_providers: tuple[str, ...] = ("zenmux",)
    sources = [
        PricingSource(url=PRICING_URL, description="ZenMux frontend model pricing API"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_json(PRICING_URL, cache_key="zenmux-list-by-filter")]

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
    source_slug = str(row.get("slug") or "").strip()
    model_name = _strip_model_prefix(source_slug) or _display_name(row)
    if not model_name:
        return None

    variable_pricings = _variable_pricings(row.get("variable_pricings"))
    prices_by_kind: dict[str, FlatPrice | TieredPrice] = {}
    raw_token_pricings: list[dict[str, Any]] = []
    other_pricings: list[dict[str, Any]] = []

    for item in variable_pricings:
        if not isinstance(item, dict):
            continue
        fee_code = str(item.get("feeItemCode") or "")
        kind = _PRICE_KIND_BY_FEE_CODE.get(fee_code)
        if kind is None:
            other_pricings.append(item)
            continue

        if fee_code == "input_cache_read" and _has_component_code(item, "cacheType"):
            explicit_item = _fee_item_with_component_value(item, "cacheType", "explicit_cache")
            implicit_item = _fee_item_with_component_value(item, "cacheType", "implicit_cache")
            explicit_price = _price_from_fee_item(explicit_item, document) if explicit_item is not None else None
            implicit_price = _price_from_fee_item(implicit_item, document) if implicit_item is not None else None
            if explicit_price is not None:
                prices_by_kind["cache_read"] = explicit_price
                raw_token_pricings.append(explicit_item)
            if implicit_price is not None:
                prices_by_kind["implicit_cache_read"] = implicit_price
                raw_token_pricings.append(implicit_item)
            if explicit_price is None and implicit_price is None:
                other_pricings.append(item)
            continue

        price = _price_from_fee_item(item, document)
        if price is None:
            other_pricings.append(item)
            continue
        prices_by_kind[kind] = price
        raw_token_pricings.append(item)

    if not prices_by_kind:
        return None

    aliases = [
        alias
        for alias in _aliases(row.get("aliases"), model_name)
        if "/" not in alias
    ]
    return ModelPricing(
        id=normalize_model_id(model_name),
        name=model_name,
        aliases=aliases,
        currency="USD",
        prices=PriceSet(
            input=prices_by_kind.get("input"),
            output=prices_by_kind.get("output"),
            cache_read=prices_by_kind.get("cache_read"),
            cache_write=prices_by_kind.get("cache_write"),
            cache_write_long=prices_by_kind.get("cache_write_long"),
            implicit_cache_read=prices_by_kind.get("implicit_cache_read"),
        ),
        limits=ModelLimits(
            context_tokens=optional_token_count(row.get("context_length")),
            max_output_tokens=optional_token_count(row.get("max_completion_tokens")),
        ),
        input_modalities=_input_modalities(row.get("input_modalities")),
        metadata={
            "source_slug": source_slug,
            "source_name": row.get("name"),
            "author": row.get("author"),
            "author_name": row.get("authorName"),
            "suitable_api": row.get("suitable_api"),
            "source_token_pricings": raw_token_pricings,
            "source_other_pricings": other_pricings,
        },
    )


def _input_modalities(value: object) -> list[Modality] | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"invalid ZenMux input_modalities {value!r}")
    return map_modalities(value.split(","), _MODALITIES)


def _variable_pricings(value: object) -> list[Any]:
    if isinstance(value, list):
        return value
    if not isinstance(value, str) or not value.strip():
        return []
    parsed = json.loads(value)
    return parsed if isinstance(parsed, list) else []


def _strip_model_prefix(slug: str) -> str:
    if "/" not in slug:
        return slug
    return slug.rsplit("/", 1)[1].strip()


def _display_name(row: dict[str, Any]) -> str:
    name = str(row.get("name") or "").strip()
    if ":" in name:
        return name.split(":", 1)[1].strip()
    return name


def _aliases(value: object, model_name: str) -> list[str]:
    aliases = value if isinstance(value, list) else []
    normalized: list[str] = []
    seen = {model_name}
    for alias in aliases:
        if not isinstance(alias, str):
            continue
        alias = _strip_model_prefix(alias.strip())
        if not alias or alias in seen:
            continue
        normalized.append(alias)
        seen.add(alias)
    return normalized


def _price_from_fee_item(item: dict[str, Any], document: RawDocument) -> FlatPrice | TieredPrice | None:
    records = item.get("feeRecords")
    if not isinstance(records, list):
        return None
    token_records = [
        record
        for record in records
        if isinstance(record, dict)
        and _record_charge_unit(record) == "millionTokens"
        and _record_uses_supported_dimensions(record)
    ]
    if not token_records:
        return None

    tiers = [_tier_from_record(record) for record in token_records]
    tiers = [tier for tier in tiers if tier is not None]
    if not tiers:
        return None

    label = str(item.get("feeItemCode") or item.get("feeItemName") or "token")
    if len(tiers) == 1 and _is_unbounded_tier(tiers[0]):
        return FlatPrice(
            price=tiers[0].price,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {tiers[0].price} USD / 1M tokens",
        )
    normalized_tiers = _normalize_overlapping_boundaries(sorted(tiers, key=_tier_sort_key))
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: ZenMux variable pricing table",
        basis=_tier_basis(normalized_tiers),
        tiers=normalized_tiers,
    )


def _has_component_code(item: dict[str, Any], code: str) -> bool:
    records = item.get("feeRecords")
    if not isinstance(records, list):
        return False
    return any(
        component.get("code") == code
        for record in records
        if isinstance(record, dict)
        for component in _components(record)
    )


def _fee_item_with_component_value(
    item: dict[str, Any],
    code: str,
    value: str,
) -> dict[str, Any] | None:
    records = item.get("feeRecords")
    if not isinstance(records, list):
        return None
    filtered = [
        record
        for record in records
        if isinstance(record, dict)
        and any(component.get("code") == code and component.get("value") == value for component in _components(record))
    ]
    if not filtered:
        return None
    return {
        **item,
        "feeItemCode": f"{item.get('feeItemCode')}_{value}",
        "feeRecords": filtered,
    }


def _record_charge_unit(record: dict[str, Any]) -> str | None:
    for component in _components(record):
        if component.get("code") == "chargeUnit":
            return str(component.get("value") or "")
    return None

def _record_uses_supported_dimensions(record: dict[str, Any]) -> bool:
    return all(
        component.get("code") in _TOKEN_COMPONENT_CODES | _NON_PRICING_COMPONENT_CODES
        for component in _components(record)
    )


def _tier_from_record(record: dict[str, Any]) -> PriceTier | None:
    try:
        price = Decimal(str(record["feeRate"]))
    except (KeyError, ValueError):
        return None

    prompt_bounds = _token_bounds(record, "promptKToken")
    k_token_bounds = _token_bounds(record, "kTokens")
    if k_token_bounds != (None, None):
        prompt_bounds = k_token_bounds
    completion_bounds = _token_bounds(record, "completionKToken")
    return PriceTier(
        min_input_tokens=prompt_bounds[0],
        max_input_tokens=prompt_bounds[1],
        min_output_tokens=completion_bounds[0],
        max_output_tokens=completion_bounds[1],
        price=price,
    )


def _token_bounds(record: dict[str, Any], code: str) -> tuple[int | None, int | None]:
    for component in _components(record):
        if component.get("code") == code:
            return _range_to_tokens(component.get("value"))
    return (0, None) if code == "promptKToken" else (None, None)


def _range_to_tokens(value: object) -> tuple[int, int | None]:
    if not isinstance(value, str):
        return (0, None)
    payload = json.loads(value)
    lower = Decimal(str(payload.get("lowerLimit") or 0))
    upper = Decimal(str(payload.get("upperLimit") or _UNBOUNDED_K_TOKENS))
    include_lower = bool(payload.get("includeLowerLimit", True))
    include_upper = bool(payload.get("includeUpperLimit", True))

    min_tokens = int(lower * 1000)
    if not include_lower:
        min_tokens += 1
    if upper >= _UNBOUNDED_K_TOKENS:
        max_tokens = None
    else:
        max_tokens = int(upper * 1000)
        if not include_upper:
            max_tokens -= 1
    return (min_tokens, max_tokens)


def _components(record: dict[str, Any]) -> list[dict[str, Any]]:
    components = record.get("components")
    return [component for component in components if isinstance(component, dict)] if isinstance(components, list) else []


def _is_unbounded_tier(tier: PriceTier) -> bool:
    return (
        tier.min_input_tokens == 0
        and tier.max_input_tokens is None
        and tier.min_output_tokens is None
        and tier.max_output_tokens is None
    )


def _tier_basis(tiers: list[PriceTier]) -> str:
    has_input_bounds = any(tier.max_input_tokens is not None for tier in tiers)
    has_output_bounds = any(tier.min_output_tokens is not None for tier in tiers)
    if has_input_bounds and has_output_bounds:
        return "input_output_tokens"
    if has_output_bounds:
        return "output_tokens"
    return "input_tokens"


def _tier_sort_key(tier: PriceTier) -> tuple[int, int, Decimal]:
    return (
        tier.min_input_tokens or 0,
        tier.min_output_tokens or 0,
        tier.price,
    )


def _normalize_overlapping_boundaries(tiers: list[PriceTier]) -> list[PriceTier]:
    normalized: list[PriceTier] = []
    for tier in tiers:
        adjusted = tier
        for previous in normalized:
            if not _same_output_bounds(previous, adjusted):
                continue
            if (
                previous.max_input_tokens is not None
                and adjusted.min_input_tokens is not None
                and adjusted.min_input_tokens <= previous.max_input_tokens
            ):
                adjusted = adjusted.model_copy(update={"min_input_tokens": previous.max_input_tokens + 1})
        normalized.append(adjusted)
    return normalized


def _same_output_bounds(left: PriceTier, right: PriceTier) -> bool:
    return (
        left.min_output_tokens == right.min_output_tokens
        and left.max_output_tokens == right.max_output_tokens
    )
