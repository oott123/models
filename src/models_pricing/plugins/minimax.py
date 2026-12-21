from __future__ import annotations

import re
from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import (
    normalize_model_id,
    parse_amount,
    parse_reasoning_efforts,
    parse_token_count,
)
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
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://platform.minimaxi.com/docs/pricing/overview.md"
TEXT_GENERATION_URL = "https://platform.minimaxi.com/docs/guides/text-generation.md"
MODELS_MATRIX_URL = "https://platform.minimaxi.com/docs/guides/text-models-matrix.md"

_MODEL_COLUMN = "模型"
_CONTEXT_TABLE_MODEL_COLUMN = "模型名称"
_CONTEXT_COLUMN = "上下文窗口"

# Language-model price columns, matched by header prefix because upstream appends
# the billing unit to each title ("输入价格  元/百万 tokens").
_PRICE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("输入价格", "input", "Input"),
    ("输出价格", "output", "Output"),
    ("缓存读取", "cache_read", "Cache Read"),
    ("缓存写入", "cache_write", "Cache Write"),
)
_REQUIRED_COLUMNS = ("输入价格", "输出价格")

# The page lists the standard service first, then a priority service billed at
# 1.5x (enabled per-request via `service_tier`). The export carries one price per
# model, so only the standard tier is published. The service headings appear as
# tab markers ("[tab] 标准" / "[tab] 优先") and may be blockquoted.
_PRIORITY_MARKER = re.compile(r"^\s*(?:>\s?)*\[tab\]\s*优先", re.M)

# Third-party models (e.g. DeepSeek-Flash) list one row per time-of-day band:
# 高峰 (peak, the list price) and 空闲 (off-peak, half price). The schema has no
# time dimension, so the peak row is kept and off-peak rows are dropped.
_OFF_PEAK_MARKER = "空闲"

# The model matrix page has a parameter table whose effort column (headed by
# the per-protocol field names, "`output_config.effort` `reasoning_effort` …")
# lists each model's levels and default ("`low` / … / `max` 默认 `max`"), or
# "不支持深度调节" for models without effort control. One row may name several
# models as inline code.
_EFFORT_COLUMN = "`output_config.effort`"
_EFFORT_LEVELS = re.compile(r"`[a-z]+`(?:\s*/\s*`[a-z]+`)+")
_EFFORT_DEFAULT = re.compile(r"默认 `(?P<value>[a-z]+)`")
_NO_EFFORT = "不支持深度调节"


class Plugin:
    provider_id = "minimax"
    provider_name = "MiniMax"
    homepage = "https://platform.minimaxi.com"
    models_dev_providers: tuple[str, ...] = ("minimax-cn", "minimax")
    sources = [
        PricingSource(url=PRICING_URL, description="MiniMax pay-as-you-go pricing documentation"),
        PricingSource(url=TEXT_GENERATION_URL, description="MiniMax text generation model overview"),
        PricingSource(url=MODELS_MATRIX_URL, description="MiniMax text model comparison"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [
            context.fetch.get_text(PRICING_URL, cache_key="minimax-pricing-overview"),
            context.fetch.get_text(TEXT_GENERATION_URL, cache_key="minimax-text-generation"),
            context.fetch.get_text(MODELS_MATRIX_URL, cache_key="minimax-text-models-matrix"),
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = next(document for document in documents if document.url == PRICING_URL)
        models: dict[str, ModelPricing] = {}
        for table in extract_html_or_markdown_tables(_language_section(document.content)):
            if not _is_text_pricing_table(table):
                continue
            for model in _models_from_table(table, document):
                models.setdefault(model.id, model)

        for text_generation in (document for document in documents if document.url == TEXT_GENERATION_URL):
            for model_id, context_tokens in _context_windows(text_generation).items():
                if model_id in models:
                    models[model_id] = models[model_id].model_copy(
                        update={"limits": ModelLimits(context_tokens=context_tokens)}
                    )
        for matrix in (document for document in documents if document.url == MODELS_MATRIX_URL):
            for model_id, (efforts, default) in _reasoning_efforts(matrix).items():
                if model_id in models:
                    models[model_id] = models[model_id].model_copy(
                        update={"reasoning_efforts": efforts, "default_reasoning_effort": default}
                    )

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
            models=list(models.values()),
        )


def _context_windows(document: RawDocument) -> dict[str, int]:
    windows: dict[str, int] = {}
    for table in extract_html_or_markdown_tables(document.content):
        for row in table:
            cells = {_normalize_header(header): value for header, value in row.items()}
            if _CONTEXT_TABLE_MODEL_COLUMN not in cells or _CONTEXT_COLUMN not in cells:
                continue
            model_name = cells[_CONTEXT_TABLE_MODEL_COLUMN].replace("**", "").replace("`", "").strip()
            windows[normalize_model_id(model_name)] = parse_token_count(cells[_CONTEXT_COLUMN])
    if not windows:
        raise ValueError("expected MiniMax model table with a 上下文窗口 column")
    return windows


def _reasoning_efforts(document: RawDocument) -> dict[str, tuple[list[ReasoningEffort], ReasoningEffort | None]]:
    levels: dict[str, tuple[list[ReasoningEffort], ReasoningEffort | None]] = {}
    for table in extract_html_or_markdown_tables(document.content):
        for row in table:
            column = next((header for header in row if header.startswith(_EFFORT_COLUMN)), None)
            if column is None:
                continue
            value = row[column]
            if _NO_EFFORT in value:
                efforts: list[ReasoningEffort] = []
                default: ReasoningEffort | None = None
            else:
                listed = _EFFORT_LEVELS.search(value)
                default_match = _EFFORT_DEFAULT.search(value)
                if listed is None or default_match is None:
                    raise ValueError(f"unrecognized MiniMax effort cell {value!r}")
                efforts = parse_reasoning_efforts(level.strip().strip("`") for level in listed.group(0).split("/"))
                default = parse_reasoning_efforts([default_match.group("value")])[0]
            for model in re.findall(r"`([^`]+)`", row.get(_MODEL_COLUMN, "")):
                levels[normalize_model_id(model)] = (efforts, default)
    if not levels:
        raise ValueError("expected MiniMax model matrix with an effort column")
    return levels


def _language_section(content: str) -> str:
    start = content.find("## 语言模型")
    if start == -1:
        return content
    end = content.find("## 视频", start)
    section = content[start:end] if end != -1 else content[start:]
    priority = _PRIORITY_MARKER.search(section)
    if priority is not None:
        section = section[: priority.start()]
    return section


def _normalize_header(value: str) -> str:
    return value.replace("**", "").split("<br", 1)[0].strip()


def _column_field(header: str) -> str | None:
    normalized = _normalize_header(header)
    for prefix, field, _ in _PRICE_COLUMNS:
        if normalized.startswith(prefix):
            return field
    return None


def _is_text_pricing_table(table: list[dict[str, str]]) -> bool:
    if not table:
        return False
    headers = [_normalize_header(header) for header in table[0]]
    if not any(header.startswith(_MODEL_COLUMN) for header in headers):
        return False
    return all(any(header.startswith(required) for header in headers) for required in _REQUIRED_COLUMNS)


class _ParsedRow:
    def __init__(
        self,
        *,
        model_name: str,
        bounds: tuple[int, int | None] | None,
        prices: dict[str, Decimal],
        source_row: dict[str, str],
    ) -> None:
        self.model_name = model_name
        self.bounds = bounds
        self.prices = prices
        self.source_row = source_row


def _models_from_table(table: list[dict[str, str]], document: RawDocument) -> list[ModelPricing]:
    grouped: dict[str, list[_ParsedRow]] = {}
    for row in table:
        cells = {_normalize_header(header): value for header, value in row.items()}
        model_cell = _model_cell(cells)
        if _OFF_PEAK_MARKER in model_cell:
            continue
        model_name, bounds = _model_and_bounds(model_cell)
        if not model_name:
            continue

        prices: dict[str, Decimal] = {}
        for header, value in cells.items():
            field = _column_field(header)
            if field is None:
                continue
            price = _price_value(value)
            if price is not None:
                prices[field] = price
        if not prices:
            continue

        grouped.setdefault(normalize_model_id(model_name), []).append(
            _ParsedRow(model_name=model_name, bounds=bounds, prices=prices, source_row=row)
        )

    return [_model_from_rows(rows, document) for rows in grouped.values()]


def _model_cell(cells: dict[str, str]) -> str:
    for header, value in cells.items():
        if header.startswith(_MODEL_COLUMN):
            return value
    return ""


def _model_and_bounds(value: str) -> tuple[str, tuple[int, int | None] | None]:
    cleaned = value.replace("**", "").replace("`", "").replace("永久五折", "").replace("\\*", "*").strip()
    name_match = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)", cleaned)
    if not name_match:
        return "", None
    name = name_match.group(1)
    bounds_match = re.search(r"([<>≤≥]=?)\s*(\d+)\s*k", cleaned[name_match.end() :], flags=re.I)
    if not bounds_match:
        return name, None
    limit = int(bounds_match.group(2)) * 1000
    if bounds_match.group(1)[0] in "<≤":
        return name, (0, limit)
    return name, (limit + 1, None)


def _price_value(value: str) -> Decimal | None:
    # Discounted cells keep the struck-through list price, e.g. "~~4.20~~ 2.10".
    stripped = re.sub(r"~~.*?~~", "", value).strip()
    if not stripped or stripped in {"-", "—", "——", "N/A"}:
        return None
    return parse_amount(stripped)


def _model_from_rows(rows: list[_ParsedRow], document: RawDocument) -> ModelPricing:
    model_name = rows[0].model_name
    metadata: dict[str, object] = {
        "source_model_name": model_name,
        "source_rows": [row.source_row for row in rows],
    }

    prices = PriceSet()
    for prefix, field, label in _PRICE_COLUMNS:
        priced = [(row.bounds, row.prices[field]) for row in rows if field in row.prices]
        if not priced:
            continue
        setattr(prices, field, _price_field(priced, document, label))

    bounds = rows[0].bounds
    if bounds is not None:
        metadata["input_tokens_min"] = bounds[0]
        metadata["input_tokens_max"] = bounds[1]

    return ModelPricing(
        id=normalize_model_id(model_name),
        name=model_name,
        aliases=[],
        currency="CNY",
        prices=prices,
        metadata=metadata,
    )


def _price_field(
    priced: list[tuple[tuple[int, int | None] | None, Decimal]],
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
            source_text=f"{label}: {price} 元 / 1M tokens",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: MiniMax input-length tiers",
        basis="input_tokens",
        tiers=[
            PriceTier(
                min_input_tokens=(bounds or (0, None))[0],
                max_input_tokens=(bounds or (0, None))[1],
                price=price,
            )
            for bounds, price in priced
        ],
    )
