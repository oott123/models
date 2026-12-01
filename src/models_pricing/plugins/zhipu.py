from __future__ import annotations

import re
from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    TieredPrice,
)
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://docs.bigmodel.cn/cn/guide/start/pricing.md"

_MODEL_COLUMN = "模型名称"

# Token-priced tables (text and vision models) split input and output rates;
# tables for image/video/speech/embedding models bill per request, character or
# minute and carry a single 单价 column, so they are skipped.
_PRICE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("输入单价", "input", "Input"),
    ("输出单价", "output", "Output"),
    ("缓存命中", "cache_read", "Cache Hit"),
)
_REQUIRED_COLUMNS = ("输入单价", "输出单价")
_CONTEXT_COLUMN = "上下文"

# Cells that price nothing per token, or price no such service at all.
_UNPRICED_VALUES = {"", "-", "—", "——", "免费", "限时免费", "不支持", "n/a"}


class Plugin:
    provider_id = "zhipu"
    provider_name = "Zhipu AI"
    homepage = "https://bigmodel.cn"
    sources = [
        PricingSource(url=PRICING_URL, description="Zhipu AI API pricing documentation"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(PRICING_URL, cache_key="zhipu-pricing")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        grouped: dict[str, list[_ParsedRow]] = {}
        for table in extract_html_or_markdown_tables(document.content):
            if not _is_token_pricing_table(table):
                continue
            for row in _table_rows(table):
                parsed = _parse_row(row)
                if parsed is None:
                    continue
                grouped.setdefault(normalize_model_id(parsed.model_name), []).append(parsed)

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
            models=[_model_from_rows(rows, document) for rows in grouped.values()],
        )


class _ParsedRow:
    def __init__(
        self,
        *,
        model_name: str,
        context: str,
        prices: dict[str, Decimal],
        source_row: dict[str, str],
    ) -> None:
        self.model_name = model_name
        self.context = context
        self.prices = prices
        self.source_row = source_row


def _normalize_header(value: str) -> str:
    return value.replace("**", "").split("<br", 1)[0].strip()


def _column_field(header: str) -> str | None:
    normalized = _normalize_header(header)
    for prefix, field, _ in _PRICE_COLUMNS:
        if normalized.startswith(prefix):
            return field
    return None


def _is_token_pricing_table(table: list[dict[str, str]]) -> bool:
    if not table:
        return False
    headers = [_normalize_header(header) for header in table[0]]
    if not any(header.startswith(_MODEL_COLUMN) for header in headers):
        return False
    return all(any(header.startswith(required) for header in headers) for required in _REQUIRED_COLUMNS)


def _table_rows(table: list[dict[str, str]]) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for row in table:
        normalized.append({_normalize_header(header): value for header, value in row.items()})
    return normalized


def _parse_row(row: dict[str, str]) -> _ParsedRow | None:
    model_name = ""
    for header, value in row.items():
        if header.startswith(_MODEL_COLUMN):
            model_name = value.replace("**", "").replace("`", "").strip()
            break
    if not model_name:
        return None

    prices: dict[str, Decimal] = {}
    for header, value in row.items():
        field = _column_field(header)
        if field is None:
            continue
        price = _price_value(value)
        if price is not None:
            prices[field] = price
    if not prices:
        return None

    context = ""
    for header, value in row.items():
        if header.startswith(_CONTEXT_COLUMN):
            context = value.strip()
            break
    return _ParsedRow(model_name=model_name, context=context, prices=prices, source_row=row)


def _price_value(value: str) -> Decimal | None:
    stripped = value.replace("**", "").strip()
    if stripped.lower() in _UNPRICED_VALUES:
        return None
    match = re.search(r"\d+(?:\.\d+)?", stripped)
    if match is None:
        return None
    return parse_amount(match.group(0))


def _model_from_rows(rows: list[_ParsedRow], document: RawDocument) -> ModelPricing:
    model_name = rows[0].model_name
    prices = PriceSet()
    for prefix, field, label in _PRICE_COLUMNS:
        priced: list[tuple[tuple[int, int | None, int | None, int | None] | None, Decimal]] = [
            (_context_bounds(row.context), row.prices[field]) for row in rows if field in row.prices
        ]
        if not priced:
            continue
        setattr(prices, field, _price_field(priced, document, label))

    return ModelPricing(
        id=normalize_model_id(model_name),
        name=model_name,
        aliases=[],
        currency="CNY",
        prices=prices,
        metadata={
            "source_model_name": model_name,
            "source_rows": [row.source_row for row in rows],
        },
    )


def _price_field(
    priced: list[tuple[tuple[int, int | None, int | None, int | None] | None, Decimal]],
    document: RawDocument,
    label: str,
) -> FlatPrice | TieredPrice:
    if len(priced) == 1 and priced[0][0] is None:
        price = priced[0][1]
        return FlatPrice(
            price=price,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {price} 元 / 百万tokens",
        )

    basis = _tier_basis([bounds for bounds, _ in priced])
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: token-range tiers",
        basis=basis,
        tiers=[
            PriceTier(
                min_input_tokens=(bounds or (0, None, None, None))[0],
                max_input_tokens=(bounds or (0, None, None, None))[1],
                min_output_tokens=(bounds or (0, None, None, None))[2],
                max_output_tokens=(bounds or (0, None, None, None))[3],
                price=price,
            )
            for bounds, price in priced
        ],
    )


def _tier_basis(bounds_list: list[tuple[int, int | None, int | None, int | None] | None]) -> str:
    has_input = any(bounds is not None and bounds[0] is not None for bounds in bounds_list)
    has_output = any(bounds is not None and bounds[2] is not None for bounds in bounds_list)
    if has_input and has_output:
        return "input_output_tokens"
    if has_output:
        return "output_tokens"
    return "input_tokens"


def _context_bounds(context: str) -> tuple[int, int | None, int | None, int | None] | None:
    """Token bounds for one row, read from its context cell.

    The cell packs an input and an output range, e.g.
    "输入 [0, 32K)，输出 [0, 0.2K)" or "输入长度 ≥32K". A bare context window
    ("1M", "128K") is a flat price, reported as no bounds.
    """
    input_min, input_max = _range(context, "输入")
    output_min, output_max = _range(context, "输出")
    if (input_min, input_max, output_min, output_max) == (None, None, None, None):
        return None
    return input_min, input_max, output_min, output_max


def _range(text: str, label: str) -> tuple[int | None, int | None]:
    segment = _label_segment(text, label)
    if segment is None:
        return None, None
    closed = re.search(r"\[\s*(\d+(?:\.\d+)?)\s*([kK]?)\s*,\s*(\d+(?:\.\d+)?)\s*([kK]?)\s*\)", segment)
    if closed:
        return _tokens(closed.group(1), closed.group(2)), _tokens(closed.group(3), closed.group(4)) - 1
    open_ended = re.search(r"[≥>=]{1,2}\s*(\d+(?:\.\d+)?)\s*([kK]?)", segment)
    if open_ended:
        return _tokens(open_ended.group(1), open_ended.group(2)), None
    return None, None


def _tokens(value: str, scale: str) -> int:
    amount = Decimal(value) * (Decimal("1000") if scale else Decimal("1"))
    return int(amount)


def _label_segment(text: str, label: str) -> str | None:
    normalized = text.replace("\\", "")
    start = normalized.find(label)
    if start == -1:
        return None
    end = len(normalized)
    for other in ("输入", "输出"):
        index = normalized.find(other, start + len(label))
        if index != -1:
            end = min(end, index)
    return normalized[start:end]
