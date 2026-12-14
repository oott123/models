from __future__ import annotations

import re

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import map_modalities, normalize_model_id, optional_token_count, parse_amount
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
from models_pricing.plugins._table import extract_html_or_markdown_tables

# The docs moved to mimo.mi.com; platform.xiaomimimo.com/docs now only serves
# an SPA shell without the pricing tables.
PRICING_URL = "https://mimo.mi.com/docs/en-US/price/pay-as-you-go"
MODELS_URL = "https://platform.xiaomimimo.com/api/v1/models"
_MODEL_ID_PREFIX = "xiaomi/"
_MODALITIES: dict[str, Modality] = {"text": "text", "image": "image", "video": "video", "audio": "audio"}


class Plugin:
    provider_id = "xiaomi"
    provider_name = "Xiaomi MiMo"
    homepage = "https://platform.xiaomimimo.com"
    models_dev_providers: tuple[str, ...] = ("xiaomi",)
    sources = [
        PricingSource(url=PRICING_URL, description="Xiaomi MiMo pricing and rate limits documentation"),
        PricingSource(url=MODELS_URL, description="Xiaomi MiMo public model list API"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [
            context.fetch.get_text(PRICING_URL, cache_key="xiaomi-pricing"),
            context.fetch.get_text(MODELS_URL, cache_key="xiaomi-models"),
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = next(item for item in documents if item.url != MODELS_URL)
        capabilities = _capabilities(next((item for item in documents if item.url == MODELS_URL), None))
        tables = extract_html_or_markdown_tables(document.content)
        pricing_tables: list[list[_ParsedRow]] = []
        for table in tables:
            currency = "CNY" if not pricing_tables else "USD"
            rows = _parse_pricing_table(table, document, currency=currency)
            if rows:
                pricing_tables.append(rows)
            if len(pricing_tables) == 2:
                break
        if len(pricing_tables) < 2:
            raise ValueError("expected Xiaomi domestic and overseas pricing tables")

        domestic_rows, overseas_rows = pricing_tables
        overseas_by_model = {row.model_id: row for row in overseas_rows}

        models = []
        for row in domestic_rows:
            model = _model_from_row(
                row,
                document,
                overseas_by_model.get(row.model_id),
                capabilities.get(row.model_id),
            )
            if _has_token_pricing(model.prices):
                models.append(model)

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


class _ParsedRow:
    def __init__(
        self,
        *,
        model_id: str,
        model_name: str,
        currency: str,
        cache_read_tiers: list[PriceTier],
        input_tiers: list[PriceTier],
        output_tiers: list[PriceTier],
        source_columns: dict[str, str],
    ) -> None:
        self.model_id = model_id
        self.model_name = model_name
        self.currency = currency
        self.cache_read_tiers = cache_read_tiers
        self.input_tiers = input_tiers
        self.output_tiers = output_tiers
        self.source_columns = source_columns


def _parse_pricing_table(table: list[dict[str, str]], document: RawDocument, *, currency: str) -> list[_ParsedRow]:
    rows: list[_ParsedRow] = []
    for raw_row in table:
        cells = _price_cells(raw_row)
        if cells is None:
            continue
        model_names = _extract_model_names(cells[0])
        if not model_names:
            continue

        if len(cells) >= 7:
            first_max = 256_000
            second_range = _range_tiers(
                cache_read=_price_tier(cells[4], 256_001, None),
                input=_price_tier(cells[5], 256_001, None),
                output=_price_tier(cells[6], 256_001, None),
            )
        else:
            first_max = None
            second_range = _range_tiers(cache_read=None, input=None, output=None)
        first_range = _range_tiers(
            cache_read=_price_tier(cells[1], 0, first_max),
            input=_price_tier(cells[2], 0, first_max),
            output=_price_tier(cells[3], 0, first_max),
        )

        for model_name in model_names:
            rows.append(
                _ParsedRow(
                    model_id=normalize_model_id(model_name),
                    model_name=model_name,
                    currency=currency,
                    cache_read_tiers=[*first_range["cache_read"], *second_range["cache_read"]],
                    input_tiers=[*first_range["input"], *second_range["input"]],
                    output_tiers=[*first_range["output"], *second_range["output"]],
                    source_columns={
                        "input_cache_hit_0_256k": cells[1],
                        "input_cache_miss_0_256k": cells[2],
                        "output_0_256k": cells[3],
                        **(
                            {
                                "input_cache_hit_256k_1m": cells[4],
                                "input_cache_miss_256k_1m": cells[5],
                                "output_256k_1m": cells[6],
                            }
                            if len(cells) >= 7
                            else {}
                        ),
                    },
                )
            )
    return rows


def _price_cells(raw_row: dict[str, str]) -> list[str] | None:
    """Model and price cells for a row, dropping the service tier column.

    The current pricing page splits each table into `Real-time API` and
    `Batch API` row groups; only the standard real-time tier is exported.
    """
    if "Inference Type" not in raw_row:
        cells = list(raw_row.values())
        return cells if len(cells) >= 4 else None
    if raw_row["Inference Type"].strip() != "Real-time API":
        return None
    return [
        raw_row.get("Model Name", ""),
        raw_row.get("Input (Cache Hit)", ""),
        raw_row.get("Input (Cache Miss)", ""),
        raw_row.get("Output", ""),
    ]


def _extract_model_names(value: str) -> list[str]:
    quoted = [match.strip() for match in re.findall(r"`([^`]+)`", value)]
    if quoted:
        return quoted
    return re.findall(r"\bmimo-[a-z0-9.-]+\b", value, flags=re.I)


def _range_tiers(
    *,
    cache_read: PriceTier | None,
    input: PriceTier | None,
    output: PriceTier | None,
) -> dict[str, list[PriceTier]]:
    return {
        "cache_read": [cache_read] if cache_read is not None else [],
        "input": [input] if input is not None else [],
        "output": [output] if output is not None else [],
    }


def _price_tier(value: str, min_input_tokens: int, max_input_tokens: int | None) -> PriceTier | None:
    stripped = value.strip()
    if not stripped or stripped in {"-", "—", "N/A"} or "free" in stripped.lower():
        return None
    return PriceTier(
        min_input_tokens=min_input_tokens,
        max_input_tokens=max_input_tokens,
        price=parse_amount(stripped),
    )


def _capabilities(document: RawDocument | None) -> dict[str, tuple[ModelLimits, list[Modality] | None]]:
    if document is None:
        return {}
    payload = document.json()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("expected Xiaomi model list data array")

    capabilities: dict[str, tuple[ModelLimits, list[Modality] | None]] = {}
    for row in rows:
        source_id = row["id"]
        if not source_id.startswith(_MODEL_ID_PREFIX):
            raise ValueError(f"unexpected Xiaomi model id {source_id!r}")
        # architecture.modality collapses inputs to "text->text" even for
        # models that list image input, so only input_modalities is used.
        input_modalities = row["architecture"].get("input_modalities")
        capabilities[normalize_model_id(source_id.removeprefix(_MODEL_ID_PREFIX))] = (
            ModelLimits(
                context_tokens=optional_token_count(row.get("context_length")),
                max_output_tokens=optional_token_count(row.get("max_output_length")),
            ),
            map_modalities(input_modalities, _MODALITIES) if input_modalities else None,
        )
    return capabilities


def _model_from_row(
    row: _ParsedRow,
    document: RawDocument,
    overseas_row: _ParsedRow | None,
    capabilities: tuple[ModelLimits, list[Modality] | None] | None,
) -> ModelPricing:
    prices = PriceSet(
        input=_price_from_tiers(row.input_tiers, document, "Input (Cache Miss)"),
        output=_price_from_tiers(row.output_tiers, document, "Output"),
        cache_read=_price_from_tiers(row.cache_read_tiers, document, "Input (Cache Hit)"),
        cache_write=None,
        cache_write_long=None,
        implicit_cache_read=None,
    )
    metadata: dict[str, object] = {
        "source_model_name": row.model_name,
        "source_columns": row.source_columns,
        "pricing_region": "domestic",
        "rate_limits": {
            "rpm": 100,
            "tpm": 10_000_000,
        },
    }
    if overseas_row is not None:
        metadata["overseas_pricing"] = {
            "currency": overseas_row.currency,
            "source_columns": overseas_row.source_columns,
            "prices_per_1m_tokens": {
                "input": _tier_metadata(overseas_row.input_tiers),
                "output": _tier_metadata(overseas_row.output_tiers),
                "cache_read": _tier_metadata(overseas_row.cache_read_tiers),
            },
        }

    limits, input_modalities = capabilities if capabilities is not None else (ModelLimits(), None)
    return ModelPricing(
        id=row.model_id,
        name=row.model_name,
        aliases=[],
        currency=row.currency,
        prices=prices,
        limits=limits,
        input_modalities=input_modalities,
        metadata=metadata,
    )


def _has_token_pricing(prices: PriceSet) -> bool:
    return any(
        price is not None
        for price in (
            prices.input,
            prices.output,
            prices.cache_read,
            prices.cache_write,
            prices.cache_write_long,
            prices.implicit_cache_read,
        )
    )


def _price_from_tiers(tiers: list[PriceTier], document: RawDocument, label: str) -> FlatPrice | TieredPrice | None:
    if not tiers:
        return None
    if len(tiers) == 1:
        return FlatPrice(
            price=tiers[0].price,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {tiers[0].price} / 1M tokens",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: tiered by input token count",
        tiers=tiers,
    )


def _tier_metadata(tiers: list[PriceTier]) -> list[dict[str, object]]:
    return [
        {
            "min_input_tokens": tier.min_input_tokens,
            "max_input_tokens": tier.max_input_tokens,
            "price": tier.price,
        }
        for tier in tiers
    ]
