"""Shared client for the Alibaba Cloud Model Studio marketplace gateway.

Bailian (bailian.console.aliyun.com) and Qwen Cloud (www.qwencloud.com) render
their model marketplaces from the same public gateway API; they differ only in
gateway host, console site, price currency and display language.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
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
    PriceKind,
    PriceSet,
    PriceTier,
    TieredPrice,
)

_GATEWAY_PRODUCT = "sfm_bailian"
_LIST_API = "zeldaHttp.dashscopeModel./zelda/api/v1/modelCenter/listFoundationModels"
# The gateway rejects larger pages with PAGE_SIZE_EXCEEDED.
_PAGE_SIZE = 60

# Text-token price types. Omni models bill text-only traffic under their own
# type names; audio, image, batch and thinking-mode types are not exported.
_PRICE_KIND_BY_TYPE: dict[str, PriceKind] = {
    "input_token": "input",
    "omni_input_token": "input",
    "output_token": "output",
    "omni_output_token": "output",
    "input_token_cache_read": "cache_read",
    "input_token_cache_creation_5m": "cache_write",
    "input_token_cache_creation_1h": "cache_write_long",
    "input_token_cache": "implicit_cache_read",
    "omni_input_token_cache": "implicit_cache_read",
}
# DeepSeek models are priced per time-of-day band. The export schema has no
# time dimension, so the peak (list) price is kept and off-peak is dropped.
_SKIPPED_TIME_BANDS = {"offpeak"}
_MODALITIES: dict[str, Modality] = {"Text": "text", "Image": "image", "Video": "video", "Audio": "audio"}


@dataclass(frozen=True)
class ModelStudioSite:
    name: str
    gateway_host: str
    action: str
    region: str
    console_site: str
    domain: str
    language: str
    currency: str
    # priceUnit label of per-million-token prices, in the site language.
    token_unit: str
    cache_prefix: str

    @property
    def models_api_url(self) -> str:
        return (
            f"https://{self.gateway_host}/data/api.json"
            f"?action={self.action}&product={_GATEWAY_PRODUCT}&api={_LIST_API}"
        )


def fetch_models(site: ModelStudioSite, context: PluginContext) -> list[RawDocument]:
    documents = [_fetch_page(site, context, 1)]
    try:
        total = _page_data(site, documents[0])["total"]
    except ValueError:
        # parse_models() reports the failed gateway response.
        return documents
    for page in range(2, math.ceil(total / _PAGE_SIZE) + 1):
        documents.append(_fetch_page(site, context, page))
    return documents


def parse_models(site: ModelStudioSite, documents: list[RawDocument]) -> list[ModelPricing]:
    models: list[ModelPricing] = []
    for document in documents:
        for group in _page_data(site, document)["list"]:
            for item in group.get("items") or []:
                model = _model_from_item(site, item, group, document)
                if model is not None:
                    models.append(model)
    return models


def _fetch_page(site: ModelStudioSite, context: PluginContext, page: int) -> RawDocument:
    params = {
        "Api": _LIST_API,
        "Data": {
            "cornerstoneParam": {
                "consoleSite": site.console_site,
                "domain": site.domain,
                "productCode": "p_efm",
                "protocol": "V2",
                "xsp_lang": site.language,
            },
            "V": "1.0",
            "input": {"pageNo": page, "pageSize": _PAGE_SIZE, "group": True, "queryPrice": True},
        },
    }
    return context.fetch.post_form(
        site.models_api_url,
        {
            "product": _GATEWAY_PRODUCT,
            "action": site.action,
            "region": site.region,
            "params": json.dumps(params),
        },
        cache_key=f"{site.cache_prefix}-models-page-{page}",
    )


def _page_data(site: ModelStudioSite, document: RawDocument) -> dict[str, Any]:
    # The gateway answers HTTP 200 for every outcome; failures only show up in
    # the nested success flags.
    payload = document.json()
    gateway = payload.get("data") or {}
    result = (gateway.get("DataV2") or {}).get("data") or {}
    if not gateway.get("success") or not result.get("success"):
        message = result.get("message") or gateway.get("errorMsg") or "unknown error"
        raise ValueError(f"{site.name} model list request failed: {message}")
    return result["data"]


def _model_from_item(
    site: ModelStudioSite,
    item: dict[str, Any],
    group: dict[str, Any],
    document: RawDocument,
) -> ModelPricing | None:
    prices = _price_set(site, item, document)
    if prices is None:
        return None

    model_id = item["model"]
    modalities = (item.get("inferenceMetadata") or {}).get("request_modality")
    offline_time = ((item.get("offlineInfo") or {}).get("inference") or {}).get("offlineTime")
    return ModelPricing(
        id=normalize_model_id(model_id),
        name=item.get("name") or model_id,
        aliases=[],
        currency=site.currency,
        prices=prices,
        limits=ModelLimits(
            context_tokens=optional_token_count(item.get("contextWindow")),
            max_input_tokens=optional_token_count(item.get("maxInputTokens")),
            max_output_tokens=optional_token_count(item.get("maxOutputTokens")),
        ),
        input_modalities=map_modalities(modalities, _MODALITIES) if modalities else None,
        metadata={
            "source_model": model_id,
            "source_group": group["model"],
            "vendor": item.get("provider"),
            "capabilities": item.get("capabilities") or [],
            "features": item.get("features") or [],
            "offline_time": offline_time,
        },
    )


def _price_set(site: ModelStudioSite, item: dict[str, Any], document: RawDocument) -> PriceSet | None:
    # Context-length tiered models list their prices per input range under
    # multiPrices; every other model has a single flat price list.
    ranges = item.get("multiPrices")
    if ranges:
        price_lists = [(_range_bounds(entry), entry.get("prices") or []) for entry in ranges]
    else:
        price_lists = [((0, None), item.get("prices") or [])]

    tiers: dict[PriceKind, list[PriceTier]] = {}
    labels: dict[PriceKind, str] = {}
    for (lower, upper), entries in price_lists:
        seen: set[PriceKind] = set()
        for entry in entries:
            kind = _PRICE_KIND_BY_TYPE.get(entry["type"])
            if kind is None or entry.get("timeBand") in _SKIPPED_TIME_BANDS:
                continue
            if entry["priceUnit"] != site.token_unit:
                raise ValueError(f"unexpected {site.name} price unit {entry['priceUnit']!r} for {item['model']}")
            if kind in seen:
                raise ValueError(f"duplicate {site.name} {kind} price for {item['model']}")
            seen.add(kind)
            labels[kind] = entry.get("priceName") or entry["type"]
            tiers.setdefault(kind, []).append(
                PriceTier(min_input_tokens=lower, max_input_tokens=upper, price=_effective_price(entry))
            )

    if "input" not in tiers and "output" not in tiers:
        return None
    return PriceSet(
        **{kind: _price(site, kind_tiers, labels[kind], document) for kind, kind_tiers in tiers.items()},
    )


def _range_bounds(entry: dict[str, Any]) -> tuple[int, int | None]:
    # Ranges read "32k<Input<=256k": the start is exclusive, the end inclusive.
    start = int(entry["rangeStart"])
    end = entry.get("rangeEnd")
    return (start + 1 if start else 0), (int(end) if end is not None else None)


def _effective_price(entry: dict[str, Any]) -> Decimal:
    # The marketplace shows list price times discount as the price charged.
    price = Decimal(entry["price"])
    discount = entry.get("discount")
    if discount is None or discount == "":
        return price
    return price * Decimal(str(discount))


def _price(
    site: ModelStudioSite,
    tiers: list[PriceTier],
    label: str,
    document: RawDocument,
) -> FlatPrice | TieredPrice:
    if len(tiers) == 1 and tiers[0].min_input_tokens == 0 and tiers[0].max_input_tokens is None:
        return FlatPrice(
            price=tiers[0].price,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {tiers[0].price} {site.currency} / 1M tokens",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {site.name} input-length pricing tiers",
        basis="input_tokens",
        tiers=tiers,
    )
