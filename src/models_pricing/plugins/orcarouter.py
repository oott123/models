from __future__ import annotations

from decimal import Decimal
from typing import Any
from urllib.parse import quote, unquote

from models_pricing.core.fetch import FetchError, RawDocument
from models_pricing.core.normalize import map_modalities, normalize_model_id, optional_token_count
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelLimits,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    TieredPrice,
)

PRICING_URL = "https://api.orcarouter.ai/api/pricing"
DETAIL_URL_PREFIX = "https://www.orcarouter.ai/api/public/models"
# OrcaRouter lists document input as "file"; it is mapped to the PDF modality.
_MODALITIES = {"text": "text", "image": "image", "video": "video", "audio": "audio", "pdf": "pdf", "file": "pdf"}
# Per-model detail documents carry the authoritative tiered prices, but the
# endpoint regularly takes 20-40s to answer. The default 20s client timeout
# would drop them and silently fall back to ratio-derived flat prices, which
# disagree with the detail figures, so allow a wider window.
_DETAIL_TIMEOUT_SECONDS = 60.0
_BASE_PRICE_PER_1M = Decimal("2")
_DEFAULT_GROUP = "default"


class Plugin:
    provider_id = "orcarouter"
    provider_name = "OrcaRouter"
    homepage = "https://www.orcarouter.ai"
    models_dev_providers: tuple[str, ...] = ("orcarouter",)
    sources = [
        PricingSource(url=PRICING_URL, description="OrcaRouter model pricing API"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        pricing = context.fetch.get_json(PRICING_URL, cache_key="orcarouter-pricing")
        payload = pricing.json()
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        documents = [pricing]
        for row in rows:
            if not isinstance(row, dict) or not row.get("tiered_pricing"):
                continue
            model_name = str(row.get("model_name") or "").strip()
            if not model_name:
                continue
            try:
                documents.append(
                    context.fetch.get_json(
                        _detail_url(model_name),
                        cache_key=f"orcarouter-model-{normalize_model_id(model_name)}",
                        timeout=_DETAIL_TIMEOUT_SECONDS,
                    )
                )
            except FetchError:
                # The ratio endpoint remains a usable fallback when a detail
                # page is temporarily unavailable.
                continue
        return documents

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        payload = document.json()
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        group_ratio = _group_ratio(payload)
        detail_documents = _detail_documents(documents[1:])
        models = [
            model
            for row in rows
            if isinstance(row, dict)
            for model in [
                _model_from_row(
                    row,
                    document,
                    detail_documents.get(str(row.get("model_name") or "").strip()),
                    group_ratio=group_ratio,
                )
            ]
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


def _model_from_row(
    row: dict[str, Any],
    document: RawDocument,
    detail: RawDocument | None,
    *,
    group_ratio: Decimal,
) -> ModelPricing | None:
    model_name = str(row.get("model_name") or "").strip()
    if not model_name or row.get("quota_type", 0) != 0:
        return None
    enabled_groups = row.get("enable_groups")
    if isinstance(enabled_groups, list) and _DEFAULT_GROUP not in enabled_groups:
        return None

    ratio = _decimal(row.get("model_ratio"))
    if ratio is None or ratio <= 0:
        return None

    prices = _detail_prices(detail) if detail is not None else None
    if prices is None:
        input_price = ratio * _BASE_PRICE_PER_1M * group_ratio
        prices = PriceSet(
            input=_flat_price(input_price, document, f"{model_name}: input price"),
            output=_output_price(row, ratio, group_ratio, document),
            cache_read=_cache_price(row, input_price, document),
            cache_write=None,
            cache_write_long=None,
            implicit_cache_read=None,
        )
    if not any((prices.input, prices.output, prices.cache_read, prices.cache_write)):
        return None

    metadata = {
        key: row[key]
        for key in (
            "description",
            "owner_by",
            "supported_endpoint_types",
            "quality_score",
            "is_flagship",
            "is_featured",
            "pricing_version",
            "timed_pricing",
            "tiered_pricing",
        )
        if row.get(key) is not None
    }
    metadata.update(
        {
            "source_model_name": model_name,
            "model_ratio": row.get("model_ratio"),
            "completion_ratio": row.get("completion_ratio"),
            "cache_ratio": row.get("cache_ratio"),
            "group": _DEFAULT_GROUP,
            "group_ratio": group_ratio,
        }
    )
    context_tokens = optional_token_count(row.get("context_length"))
    max_output_tokens = optional_token_count(row.get("max_completion_tokens"))
    if detail is not None:
        detail_data = _detail_data(detail)
        if detail_data is not None:
            # The detail payload is the per-model source; its limits replace
            # the list values.
            context_tokens = optional_token_count(detail_data.get("context_window"))
            max_output_tokens = optional_token_count(detail_data.get("max_output"))
            metadata["detail_url"] = detail.url
    input_modalities = row.get("input_modalities")
    return ModelPricing(
        id=normalize_model_id(model_name),
        name=str(row.get("display_name") or model_name).strip(),
        aliases=[],
        currency="USD",
        prices=prices,
        limits=ModelLimits(context_tokens=context_tokens, max_output_tokens=max_output_tokens),
        input_modalities=map_modalities(input_modalities, _MODALITIES) if input_modalities else None,
        metadata=metadata,
    )


def _detail_documents(documents: list[RawDocument]) -> dict[str, RawDocument]:
    # The detail endpoint canonicalises slugs: requesting
    # ".../models/gpt-5.6-luna" answers with a payload whose own model_name is
    # "openai/gpt-5.6-luna". Keying by the payload name would collapse such
    # rows onto one document and silently leave the other on ratio-derived
    # prices, so the requested URL decides the owner instead.
    details: dict[str, RawDocument] = {}
    for document in documents:
        name = _detail_model_name(document.url)
        if name:
            details[name] = document
    return details


def _detail_model_name(url: str) -> str | None:
    prefix = f"{DETAIL_URL_PREFIX}/"
    if not url.startswith(prefix):
        return None
    return unquote(url[len(prefix) :])


def _detail_prices(document: RawDocument) -> PriceSet | None:
    data = _detail_data(document)
    if data is None or not isinstance(data.get("pricing"), dict):
        return None
    pricing = data["pricing"]
    return PriceSet(
        input=_detail_price(pricing, "input_per_million_usd", document, "Input"),
        output=_detail_price(pricing, "output_per_million_usd", document, "Output"),
        cache_read=_detail_price(pricing, "cache_read_per_million_usd", document, "Cache read"),
        cache_write=_detail_price(pricing, "cache_write_per_million_usd", document, "Cache write"),
        cache_write_long=None,
        implicit_cache_read=None,
    )


def _detail_price(
    pricing: dict[str, Any],
    key: str,
    document: RawDocument,
    label: str,
) -> FlatPrice | TieredPrice | None:
    tiers = pricing.get("tiers")
    if isinstance(tiers, list) and tiers:
        parsed: list[PriceTier] = []
        minimum = 0
        for raw_tier in tiers:
            if not isinstance(raw_tier, dict):
                continue
            amount = _decimal(raw_tier.get(key))
            if amount is None or amount < 0:
                continue
            upper = _decimal(raw_tier.get("up_to_tokens"))
            maximum = int(upper) - 1 if upper is not None and upper > 0 else None
            parsed.append(
                PriceTier(
                    min_input_tokens=minimum,
                    max_input_tokens=maximum,
                    price=amount,
                )
            )
            if maximum is not None:
                minimum = maximum + 1
        if parsed:
            if len(parsed) == 1 and parsed[0].max_input_tokens is None:
                return _flat_price(parsed[0].price, document, label)
            return TieredPrice(
                source_url=document.url,
                source_retrieved_at=document.retrieved_at,
                source_effective_date=None,
                source_text=f"{label}: OrcaRouter input-token pricing tiers",
                basis="input_tokens",
                tiers=parsed,
            )

    amount = _decimal(pricing.get(key))
    return _flat_price(amount, document, label) if amount is not None and amount >= 0 else None


def _detail_data(document: RawDocument) -> dict[str, Any] | None:
    payload = document.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    return data if isinstance(data, dict) else None


def _detail_url(model_name: str) -> str:
    return f"{DETAIL_URL_PREFIX}/{quote(model_name, safe='/')}"


def _output_price(
    row: dict[str, Any],
    ratio: Decimal,
    group_ratio: Decimal,
    document: RawDocument,
) -> FlatPrice | None:
    completion_ratio = _decimal(row.get("completion_ratio"))
    if completion_ratio is None or completion_ratio <= 0:
        return None
    amount = ratio * completion_ratio * _BASE_PRICE_PER_1M * group_ratio
    return _flat_price(amount, document, f"{row['model_name']}: output price")


def _cache_price(row: dict[str, Any], input_price: Decimal, document: RawDocument) -> FlatPrice | None:
    cache_ratio = _decimal(row.get("cache_ratio"))
    if cache_ratio is None or cache_ratio < 0:
        return None
    return _flat_price(input_price * cache_ratio, document, f"{row['model_name']}: cache read price")


def _flat_price(amount: Decimal, document: RawDocument, source_text: str) -> FlatPrice:
    return FlatPrice(
        price=amount,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{source_text} (USD per 1M tokens)",
    )


def _group_ratio(payload: object) -> Decimal:
    if not isinstance(payload, dict):
        return Decimal("1")
    ratios = payload.get("effective_group_ratio")
    if isinstance(ratios, (int, float, str, Decimal)):
        value = _decimal(ratios)
        if value is not None and value >= 0:
            return value
    ratios = payload.get("group_ratio")
    if isinstance(ratios, dict):
        value = _decimal(ratios.get(_DEFAULT_GROUP))
        if value is not None and value >= 0:
            return value
    return Decimal("1")


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None
