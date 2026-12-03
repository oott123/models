from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from models_pricing.core.fetch import FetchError
from models_pricing.core.normalize import decimal_to_json_number
from models_pricing.core.plugin import (
    PluginContext,
    PluginExecutionResult,
    PluginStatus,
    PricingPlugin,
    UnsupportedDynamicSource,
)
from models_pricing.core.schema import (
    PRICE_KINDS,
    FlatPrice,
    ModelPricing,
    PriceSet,
    PricingExport,
    ProviderPricing,
)


def run_plugin(plugin: PricingPlugin, context: PluginContext) -> PluginExecutionResult:
    try:
        documents = plugin.fetch(context)
    except FetchError as exc:
        return PluginExecutionResult(plugin.provider_id, PluginStatus.FAILED_FETCH, error=str(exc))
    except UnsupportedDynamicSource as exc:
        return PluginExecutionResult(
            plugin.provider_id,
            PluginStatus.UNSUPPORTED_DYNAMIC_SOURCE,
            error=str(exc),
        )

    try:
        pricing = plugin.parse(documents, context)
    except ValidationError as exc:
        return PluginExecutionResult(plugin.provider_id, PluginStatus.SCHEMA_INVALID, error=str(exc))
    except Exception as exc:
        return PluginExecutionResult(plugin.provider_id, PluginStatus.FAILED_PARSE, error=str(exc))

    return PluginExecutionResult(plugin.provider_id, PluginStatus.SUCCESS, pricing=pricing)


def build_export(results: list[PluginExecutionResult], generated_at: datetime | None = None) -> PricingExport:
    providers = [result.pricing for result in results if result.pricing is not None]
    sorted_providers = [_sort_provider(provider) for provider in sorted(providers, key=lambda item: item.id)]
    return PricingExport(generated_at=generated_at or datetime.now(UTC), providers=sorted_providers)


def export_to_json(pricing_export: PricingExport, *, pretty: bool = False) -> str:
    payload = _catalog_payload(pricing_export)
    payload = decimal_to_json_number(payload)
    return json.dumps(
        payload,
        ensure_ascii=False,
        indent=2 if pretty else None,
        separators=None if pretty else (",", ":"),
    ) + "\n"


def _catalog_payload(pricing_export: PricingExport) -> dict[str, object]:
    return {
        "schema_version": pricing_export.schema_version,
        "providers": [_provider_payload(provider) for provider in pricing_export.providers],
    }


def _provider_payload(provider: ProviderPricing) -> dict[str, object]:
    return {
        "id": provider.id,
        "name": provider.name,
        "models": [_model_payload(model) for model in provider.models],
    }


def _model_payload(model: ModelPricing) -> dict[str, object]:
    return {
        "id": model.id,
        "name": model.name,
        "aliases": model.aliases,
        "currency": model.currency,
        "unit": model.unit,
        "prices": _prices_payload(model.prices),
        "limits": model.limits.model_dump(exclude_none=True),
        "input_modalities": model.input_modalities,
        "reasoning_efforts": model.reasoning_efforts,
        "default_reasoning_effort": model.default_reasoning_effort,
    }


def _prices_payload(prices: PriceSet) -> dict[str, object]:
    payload: dict[str, object] = {}
    for field in PRICE_KINDS:
        price = getattr(prices, field)
        if price is None:
            continue
        if isinstance(price, FlatPrice):
            payload[field] = {"type": price.type, "price": price.price}
        else:
            payload[field] = {
                "type": price.type,
                "basis": price.basis,
                "tiers": [
                    {"min_input_tokens": tier.min_input_tokens, "price": tier.price}
                    for tier in price.tiers
                ],
            }
    return payload


def write_export(pricing_export: PricingExport, output: Path | None, *, pretty: bool = False) -> str | None:
    content = export_to_json(pricing_export, pretty=pretty)
    if output is None:
        return content
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8")
    return None


def _sort_provider(provider: ProviderPricing) -> ProviderPricing:
    return provider.model_copy(
        update={
            "sources": sorted(provider.sources, key=lambda item: item.url),
            "models": sorted(provider.models, key=lambda item: item.id),
        }
    )
