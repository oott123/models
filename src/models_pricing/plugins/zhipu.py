from __future__ import annotations

import re
from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import (
    map_modalities,
    normalize_model_id,
    parse_amount,
    parse_reasoning_efforts,
    parse_token_count,
)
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
    ReasoningEffort,
    TieredPrice,
)
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://docs.bigmodel.cn/cn/guide/start/pricing.md"
MODEL_OVERVIEW_URL = "https://docs.bigmodel.cn/cn/guide/start/model-overview.md"
MODEL_PAGE_URL_PREFIX = "https://docs.bigmodel.cn/cn/guide/models/"

# Only language and vision model pages describe token limits and input
# modalities; image, video, speech and embedding pages are not fetched.
_MODEL_PAGE_CATEGORIES = ("text", "vlm", "free")
_MODEL_PAGE_LINK = re.compile(
    r"\[(?P<name>[^\]]+)\]\(https://docs\.bigmodel\.cn/cn/guide/models/"
    r"(?P<category>[a-z-]+)/(?P<slug>[A-Za-z0-9.-]+?)(?:\.md)?(?:#[^)]*)?\)"
)
_OVERVIEW_MODEL_COLUMN = "模型"
_OVERVIEW_CONTEXT_COLUMN = "上下文"
_OVERVIEW_MAX_OUTPUT_COLUMN = "最大输出"
# The GLM-OCR row states file size and page limits ("输入：单图 ≤ 10 MB，…")
# in the context column instead of a token count.
_FILE_LIMIT_PREFIX = "输入："

# Model pages show specs as blockquoted cards ("> [card] 上下文窗口" followed by
# the value line). Pages covering several models put each model's cards in a
# "[tab] <model name>" section, one blockquote level deeper.
_CARD_LINE = re.compile(r"^(?P<depth>(?:>\s?)+)\[card\]\s*(?P<label>.+?)\s*$")
_TAB_LINE = re.compile(r"^>\s?\[tab\]\s*(?P<name>.+?)\s*$")
_CARD_FIELDS = {
    "输入模态": "input_modalities",
    "上下文窗口": "context_tokens",
    "最大输出": "max_output_tokens",
    "最大输出 Tokens": "max_output_tokens",
}
# Zhipu calls document input "文件"; it is mapped to the PDF modality.
_MODALITIES: dict[str, Modality] = {
    "文本": "text",
    "图片": "image",
    "图像": "image",
    "视频": "video",
    "音频": "audio",
    "文件": "pdf",
    "PDF": "pdf",
}
# The GLM-OCR card lists inputs as a bullet with file formats in parentheses,
# e.g. "* PDF、图片（JPG、PNG）".
_FILE_FORMAT_NOTE = re.compile(r"（[^）]*）")
# Model pages that document effort levels carry a thinking parameter table
# ("| Parameter | Values | Default | Description |") with a reasoning_effort row.
_EFFORT_TABLE_COLUMNS = {"Parameter", "Values", "Default"}
_EFFORT_PARAMETER = "`reasoning_effort`"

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
    models_dev_providers: tuple[str, ...] = ("zhipuai",)
    sources = [
        PricingSource(url=PRICING_URL, description="Zhipu AI API pricing documentation"),
        PricingSource(url=MODEL_OVERVIEW_URL, description="Zhipu AI model overview"),
        PricingSource(url=MODEL_PAGE_URL_PREFIX, description="Zhipu AI per-model documentation pages"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        overview = context.fetch.get_text(MODEL_OVERVIEW_URL, cache_key="zhipu-model-overview")
        page_urls = dict.fromkeys(row.page_url for row in _overview_rows(overview).values() if row.page_url)
        return [
            context.fetch.get_text(PRICING_URL, cache_key="zhipu-pricing"),
            overview,
            *(
                context.fetch.get_text(url, cache_key=f"zhipu-model-{url.removeprefix(MODEL_PAGE_URL_PREFIX)}")
                for url in page_urls
            ),
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = next(document for document in documents if document.url == PRICING_URL)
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
            models=_with_capabilities(
                [_model_from_rows(rows, document) for rows in grouped.values()],
                documents,
            ),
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


class _OverviewRow:
    def __init__(self, *, context_tokens: int | None, max_output_tokens: int | None, page_url: str | None) -> None:
        self.context_tokens = context_tokens
        self.max_output_tokens = max_output_tokens
        self.page_url = page_url


def _with_capabilities(models: list[ModelPricing], documents: list[RawDocument]) -> list[ModelPricing]:
    overview = next((document for document in documents if document.url == MODEL_OVERVIEW_URL), None)
    if overview is None:
        return models
    rows = _overview_rows(overview)
    page_cards: dict[str, dict[str, str]] = {}
    tab_cards: dict[str, dict[str, str]] = {}
    page_efforts: dict[str, tuple[list[ReasoningEffort], ReasoningEffort]] = {}
    for page in documents:
        if page.url.startswith(MODEL_PAGE_URL_PREFIX):
            page_cards[page.url], tabs = _model_page_cards(page.content)
            tab_cards.update(tabs)
            efforts = _page_reasoning_efforts(page.content)
            if efforts is not None:
                page_efforts[page.url] = efforts

    enriched: list[ModelPricing] = []
    for model in models:
        row = rows.get(model.id)
        tab = tab_cards.get(model.id, {})
        page = page_cards.get(row.page_url, {}) if row is not None and row.page_url else {}
        # The overview row is specific to one model, while a page's top-level
        # cards describe its whole series; a model's own tab beats both.
        context_tokens = row.context_tokens if row is not None else None
        max_output_tokens = row.max_output_tokens if row is not None else None
        if context_tokens is None and "context_tokens" in tab:
            context_tokens = parse_token_count(tab["context_tokens"])
        if max_output_tokens is None and "max_output_tokens" in tab:
            max_output_tokens = parse_token_count(tab["max_output_tokens"])
        modalities = tab.get("input_modalities") or page.get("input_modalities")
        efforts, default_effort = (
            page_efforts.get(row.page_url, (None, None)) if row is not None and row.page_url else (None, None)
        )
        enriched.append(
            model.model_copy(
                update={
                    "limits": ModelLimits(context_tokens=context_tokens, max_output_tokens=max_output_tokens),
                    "input_modalities": _input_modalities(modalities) if modalities else None,
                    "reasoning_efforts": efforts,
                    "default_reasoning_effort": default_effort,
                }
            )
        )
    return enriched


def _page_reasoning_efforts(content: str) -> tuple[list[ReasoningEffort], ReasoningEffort] | None:
    for table in extract_html_or_markdown_tables(content):
        for row in table:
            if _EFFORT_TABLE_COLUMNS <= row.keys() and row["Parameter"].strip() == _EFFORT_PARAMETER:
                efforts = parse_reasoning_efforts(value.strip().strip("`") for value in row["Values"].split(","))
                return efforts, parse_reasoning_efforts([row["Default"].strip().strip("`")])[0]
    return None


def _input_modalities(value: str) -> list[Modality]:
    words = _FILE_FORMAT_NOTE.sub("", value.removeprefix("* ")).split("、")
    return map_modalities((word.strip() for word in words), _MODALITIES)


def _overview_rows(document: RawDocument) -> dict[str, _OverviewRow]:
    rows: dict[str, _OverviewRow] = {}
    for table in extract_html_or_markdown_tables(document.content):
        for row in table:
            if not {_OVERVIEW_MODEL_COLUMN, _OVERVIEW_CONTEXT_COLUMN, _OVERVIEW_MAX_OUTPUT_COLUMN} <= row.keys():
                continue
            cell = row[_OVERVIEW_MODEL_COLUMN].strip()
            link = _MODEL_PAGE_LINK.fullmatch(cell)
            name = link.group("name") if link else cell
            page_url = None
            if link is not None and link.group("category") in _MODEL_PAGE_CATEGORIES:
                page_url = f"{MODEL_PAGE_URL_PREFIX}{link.group('category')}/{link.group('slug')}.md"
            rows.setdefault(
                normalize_model_id(name),
                _OverviewRow(
                    context_tokens=_overview_token_count(row[_OVERVIEW_CONTEXT_COLUMN]),
                    max_output_tokens=_overview_token_count(row[_OVERVIEW_MAX_OUTPUT_COLUMN]),
                    page_url=page_url,
                ),
            )
    if not rows:
        raise ValueError("expected Zhipu model overview tables with 上下文 and 最大输出 columns")
    return rows


def _overview_token_count(value: str) -> int | None:
    stripped = value.strip()
    if stripped in {"", "-"} or stripped.startswith(_FILE_LIMIT_PREFIX):
        return None
    return parse_token_count(stripped)


def _model_page_cards(content: str) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    page: dict[str, str] = {}
    tabs: dict[str, dict[str, str]] = {}
    current_tab: str | None = None
    lines = content.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("## "):
            current_tab = None
            continue
        tab = _TAB_LINE.match(line)
        if tab is not None:
            current_tab = normalize_model_id(tab.group("name"))
            continue
        card = _CARD_LINE.match(line)
        if card is None or card.group("label") not in _CARD_FIELDS:
            continue
        value = next(
            (stripped for following in lines[index + 1 :] if (stripped := following.lstrip("> ").strip())),
            "",
        )
        field = _CARD_FIELDS[card.group("label")]
        if card.group("depth").count(">") == 1:
            page.setdefault(field, value)
        elif current_tab is not None:
            tabs.setdefault(current_tab, {}).setdefault(field, value)
    return page, tabs
