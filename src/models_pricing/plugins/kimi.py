from __future__ import annotations

import re
from datetime import datetime

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, parse_amount, parse_reasoning_efforts
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelLimits,
    ModelPricing,
    PriceSet,
    PricingSource,
    ProviderPricing,
    ReasoningEffort,
)
from models_pricing.plugins._table import extract_html_or_markdown_tables

# Kimi's Markdown export (`pricing/chat.md`) now emits every pricing DocTable as
# an empty `<table>` shell: the row data only survives in the React Server
# Components payload of the page itself. Fetch the page and read the DocTable
# `columns` / `rows` props out of that payload.
PRICING_URL = "https://platform.kimi.com/docs/pricing/chat"
PARAMETERS_URL = "https://platform.kimi.com/docs/api/models-overview.md"

_MODEL_COLUMN = "模型"

_PRICE_COLUMNS: dict[str, tuple[str, str]] = {
    "输入": ("input", "Input"),
    "输出": ("output", "Output"),
    "缓存命中": ("cache_read", "Cache Read"),
    "缓存写入（5min）": ("cache_write", "Cache Write (5m)"),
    "缓存写入（1h）": ("cache_write_long", "Cache Write (1h)"),
}

# The parameter reference compares models in columns. A column header is
# either a backticked model id or a series name that a sentence above the
# table expands ("下表的 K3 系列一列适用于 `kimi-k3`、... 和 `...`。"); another
# sentence lets a model share a column ("`a` 与 `b` 的参数约束相同").
_PARAMETER_COLUMN = "参数"
_EFFORT_PARAMETER = "`reasoning_effort`"
_MODEL_ID_HEADER = re.compile(r"`(?P<id>[^`]+)`")
_COLUMN_SCOPE = re.compile(r"下表的 (?P<column>.+?)一列适用于 (?P<models>`[^`]+`(?:(?:、| 和 )`[^`]+`)*)。")
_SHARED_CONSTRAINTS = re.compile(r"`(?P<model>[^`]+)` 与 `(?P<base>[^`]+)` 的参数约束相同")
_EFFORT_CELL = re.compile(r"(?P<list>`\"[a-z]+\"`(?: / `\"[a-z]+\"`)*)（默认 `\"(?P<default>[a-z]+)\"`）")
_UNSUPPORTED_CELL = "不支持"


class Plugin:
    provider_id = "kimi"
    provider_name = "Kimi"
    homepage = "https://platform.kimi.com"
    models_dev_providers: tuple[str, ...] = ("moonshotai-cn", "moonshotai")
    sources = [
        PricingSource(url=PRICING_URL, description="Kimi model pricing documentation"),
        PricingSource(url=PARAMETERS_URL, description="Kimi model parameter reference"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [
            context.fetch.get_text(PRICING_URL, cache_key="kimi-pricing-chat"),
            context.fetch.get_text(PARAMETERS_URL, cache_key="kimi-models-overview"),
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        models: dict[str, ModelPricing] = {}
        for document in documents:
            if document.url != PRICING_URL:
                continue
            for model in _models_from_document(document):
                models.setdefault(model.id, model)

        for parameters in (document for document in documents if document.url == PARAMETERS_URL):
            for model_id, (efforts, default) in _reasoning_efforts(parameters).items():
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
                    retrieved_at=_retrieved_at_for_source(source.url, documents),
                )
                for source in self.sources
            ],
            models=list(models.values()),
        )


def _reasoning_efforts(
    document: RawDocument,
) -> dict[str, tuple[list[ReasoningEffort], ReasoningEffort | None]]:
    row = next(
        (
            row
            for table in extract_html_or_markdown_tables(document.content)
            for row in table
            if row.get(_PARAMETER_COLUMN, "").strip() == _EFFORT_PARAMETER
        ),
        None,
    )
    if row is None:
        raise ValueError("expected Kimi parameter table with a reasoning_effort row")

    scopes = {
        match.group("column").strip(): _MODEL_ID_HEADER.findall(match.group("models"))
        for match in _COLUMN_SCOPE.finditer(document.content)
    }
    efforts: dict[str, tuple[list[ReasoningEffort], ReasoningEffort | None]] = {}
    for header, cell in row.items():
        if header == _PARAMETER_COLUMN:
            continue
        model_id = _MODEL_ID_HEADER.fullmatch(header.strip())
        model_ids = [model_id.group("id")] if model_id else scopes.get(header.strip())
        if model_ids is None:
            raise ValueError(f"cannot tell which Kimi models the {header!r} column covers")
        for name in model_ids:
            efforts[normalize_model_id(name)] = _effort_cell(cell)
    for match in _SHARED_CONSTRAINTS.finditer(document.content):
        base = normalize_model_id(match.group("base"))
        if base not in efforts:
            raise ValueError(f"Kimi model {match.group('model')!r} shares constraints with unknown {base!r}")
        efforts[normalize_model_id(match.group("model"))] = efforts[base]
    return efforts


def _effort_cell(cell: str) -> tuple[list[ReasoningEffort], ReasoningEffort | None]:
    value = cell.strip()
    if value == _UNSUPPORTED_CELL:
        return [], None
    match = _EFFORT_CELL.fullmatch(value)
    if match is None:
        raise ValueError(f"unrecognized Kimi reasoning_effort cell {cell!r}")
    efforts = parse_reasoning_efforts(level.strip('`"') for level in match.group("list").split(" / "))
    return efforts, parse_reasoning_efforts([match.group("default")])[0]


def _retrieved_at_for_source(url: str, documents: list[RawDocument]) -> datetime | None:
    for document in documents:
        if document.url == url:
            return document.retrieved_at
    return documents[0].retrieved_at if documents else None


def _models_from_document(document: RawDocument) -> list[ModelPricing]:
    tables = _doc_tables(document.content)
    if not tables:
        raise ValueError("expected Kimi pricing DocTable payload")

    models: dict[str, ModelPricing] = {}
    for headers, rows, position in tables:
        context_window = _context_window_before(document.content, position)
        for row in rows:
            cells = dict(zip(headers, row, strict=False))
            model_name = _clean_cell(cells.get(_MODEL_COLUMN, ""))
            if not model_name:
                continue

            model_id = normalize_model_id(model_name)
            if model_id in models:
                continue

            metadata: dict[str, object] = {
                "source_model_name": model_name,
                "source_columns": cells,
            }

            prices = PriceSet()
            for header, (field, label) in _PRICE_COLUMNS.items():
                setattr(prices, field, _flat_price(cells.get(header, ""), document, label))

            models[model_id] = ModelPricing(
                id=model_id,
                name=model_name,
                aliases=[],
                currency="CNY",
                prices=prices,
                limits=ModelLimits(context_tokens=context_window),
                metadata=metadata,
            )
    return list(models.values())


def _context_window_before(content: str, position: int) -> int | None:
    # Each DocTable sits under a heading paragraph that states the family's
    # context window, e.g. "K3 系列模型均支持 1,048,576 tokens 上下文窗口。".
    window: int | None = None
    for match in re.finditer(r"([\d,]+) tokens 上下文窗口", content):
        if match.start() > position:
            break
        window = int(match.group(1).replace(",", ""))
    return window


def _doc_tables(content: str) -> list[tuple[list[str], list[list[str]], int]]:
    """Read every DocTable's `columns` / `rows` props from the page payload."""
    tables: list[tuple[list[str], list[list[str]], int]] = []
    for columns_match in re.finditer(r"columns:\s*\[", content):
        columns_start = content.index("[", columns_match.start())
        columns_end = _balanced_end(content, columns_start)
        columns_raw = content[columns_start + 1 : columns_end]

        rows_match = re.compile(r"rows:\s*\[").search(content, columns_end)
        if rows_match is None:
            continue
        rows_start = content.index("[", rows_match.start())
        rows_end = _balanced_end(content, rows_start)
        rows_raw = content[rows_start + 1 : rows_end]

        headers = [_header_value(token) for token in _split_top_level(columns_raw)]
        rows: list[list[str]] = []
        for row_token in _split_top_level(rows_raw):
            inner = row_token.strip()
            if inner.startswith("[") and inner.endswith("]"):
                inner = inner[1:-1]
            rows.append([_cell_value(cell) for cell in _split_top_level(inner)])

        tables.append((headers, rows, columns_match.start()))
    return tables


def _balanced_end(text: str, start: int) -> int:
    """Index of the bracket matching ``text[start]``, ignoring bracketed literals."""
    depth = 0
    quote: str | None = None
    index = start
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "`'\"":
            quote = char
        elif char in "[{(":
            depth += 1
        elif char in "]})":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise ValueError("unbalanced Kimi DocTable payload")


def _split_top_level(inner: str) -> list[str]:
    """Split a JSX array body on commas that are not nested in brackets or literals."""
    parts: list[str] = []
    buffer: list[str] = []
    depth = 0
    quote: str | None = None
    index = 0
    while index < len(inner):
        char = inner[index]
        if quote is not None:
            buffer.append(char)
            if char == "\\" and index + 1 < len(inner):
                buffer.append(inner[index + 1])
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "`'\"":
            quote = char
            buffer.append(char)
        elif char in "[{(":
            depth += 1
            buffer.append(char)
        elif char in "]})":
            depth -= 1
            buffer.append(char)
        elif char == "," and depth == 0:
            parts.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
        index += 1
    if buffer:
        parts.append("".join(buffer).strip())
    return [part for part in parts if part]


def _field_literal(expression: str, field: str) -> str | None:
    match = re.search(rf"{field}:\s*`((?:[^`\\]|\\.)*)`", expression)
    return _unescape(match.group(1)) if match else None


def _string_literal(expression: str) -> str | None:
    match = re.search(r"`((?:[^`\\]|\\.)*)`", expression)
    return _unescape(match.group(1)) if match else None


def _header_value(expression: str) -> str:
    return _field_literal(expression, "title") or _field_literal(expression, "children") or ""


def _cell_value(expression: str) -> str:
    return _field_literal(expression, "children") or _string_literal(expression) or ""


_ESCAPES = {"n": "\n", "t": "\t", "`": "`", "\\": "\\", '"': '"', "'": "'"}


def _unescape(value: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            following = value[index + 1]
            out.append(_ESCAPES.get(following, following))
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _clean_cell(value: str) -> str:
    return value.replace("`", "").strip()


def _flat_price(value: str, document: RawDocument, label: str) -> FlatPrice | None:
    # Every Kimi price cell is quoted per MTok (1M tokens).
    stripped = _clean_cell(value)
    if not stripped or stripped in {"-", "—", "——", "N/A"}:
        return None
    price = parse_amount(stripped)
    return FlatPrice(
        price=price,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {price} CNY / 1M tokens",
    )
