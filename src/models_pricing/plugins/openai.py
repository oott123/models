from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import (
    map_modalities,
    normalize_model_id,
    normalize_price_per_1m_tokens,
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

PRICING_URL = "https://developers.openai.com/api/docs/pricing.md"
MODELS_INDEX_URL = "https://developers.openai.com/api/docs/models/all.md"
MODEL_PAGE_URL_PREFIX = "https://developers.openai.com/api/docs/models/"

# The index links every model page as "/api/docs/models/<id>.md"; "compare" is
# the comparison tool, not a model.
_MODEL_PAGE_LINK = re.compile(r"\(/api/docs/models/(?P<id>[A-Za-z0-9._-]+)\.md\)")
_NON_MODEL_PAGES = {"compare"}
_MODEL_ID_LINE = re.compile(r"^Model ID: `(?P<id>[^`]+)`$", flags=re.M)
_MODEL_DETAILS_SECTION = re.compile(r"^## Model details\n(?P<body>.*?)(?=^## |\Z)", flags=re.M | re.S)
_INPUT_MODALITIES_LINE = re.compile(r"^- Input modalities: (?P<value>.+)$", flags=re.M)
_CONTEXT_WINDOW_LINE = re.compile(r"^- (?P<value>[\d,]+) context window$", flags=re.M)
_MAX_INPUT_LINE = re.compile(r"^- Maximum input tokens: (?P<value>[\d,]+)$", flags=re.M)
_MAX_OUTPUT_LINE = re.compile(r"^- (?P<value>[\d,]+) max output tokens$", flags=re.M)
_MODALITIES: dict[str, Modality] = {"text": "text", "image": "image", "audio": "audio", "video": "video"}

# Model pages state the accepted reasoning efforts in prose, worded a few
# different ways; the first matching sentence wins. Pages without one (o3,
# non-reasoning models) leave efforts to models.dev.
_EFFORT_SENTENCES = (
    re.compile(r"reasoning\.effort`? supports:? (?P<list>.+?)\.(?:\s|$)", flags=re.I),
    re.compile(r"supports reasoning\.effort: (?P<list>.+?)\.(?:\s|$)"),
    re.compile(r"supports (?P<list>`[a-z]+`(?:,? (?:and )?`[a-z]+`)*) reasoning effort settings"),
    re.compile(r"reasoning effort \((?P<list>[a-z, ]+)\)"),
)
# gpt-5-pro: "defaults to (and only supports) `reasoning.effort: high`".
_ONLY_EFFORT_SENTENCE = re.compile(r"defaults to \(and only supports\) `reasoning\.effort: (?P<value>[a-z]+)`")
_EFFORT_LIST_SEPARATOR = re.compile(r",\s*(?:and\s+)?|\s+and\s+")
_EFFORT_ITEM = re.compile(r"(?P<value>[a-z]+)(?P<default> \(default\))?")

# The pricing page splits flagship rates into short/long context columns but only
# names the boundary for some models ("(<272K context length)"); the current
# flagship generation shares the same 272K split.
_DEFAULT_LONG_CONTEXT_MIN_TOKENS = 272_000

# Cache writes are published per TTL: the default 30m tier maps to `cache_write`
# and the 12h tier to `cache_write_long`, matching how other providers expose
# their short/long cache retention rates. Older revisions of the page carried a
# single unnamed "cache writes" column, which is the same 30m tier.
_CACHE_WRITE_COLUMNS = ("short context 30m write", "short context cache writes")
_CACHE_WRITE_LONG_COLUMNS = ("short context 12h write",)
_LONG_CONTEXT_CACHE_WRITE_COLUMNS = ("long context 30m write", "long context cache writes")
_LONG_CONTEXT_CACHE_WRITE_LONG_COLUMNS = ("long context 12h write",)

_MISSING_VALUES = {"", "-", "—", "N/A"}


@dataclass(frozen=True)
class _ModelDetails:
    limits: ModelLimits
    input_modalities: list[Modality] | None
    reasoning_efforts: list[ReasoningEffort] | None
    default_reasoning_effort: ReasoningEffort | None


class Plugin:
    provider_id = "openai"
    provider_name = "OpenAI"
    homepage = "https://openai.com"
    models_dev_providers: tuple[str, ...] = ("openai",)
    sources = [
        PricingSource(url=PRICING_URL, description="OpenAI API pricing page"),
        PricingSource(url=MODELS_INDEX_URL, description="OpenAI model index and per-model detail pages"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        pricing = context.fetch.get_text(PRICING_URL, cache_key="openai-pricing")
        index = context.fetch.get_text(MODELS_INDEX_URL, cache_key="openai-models-all")
        pages = [
            context.fetch.get_text(f"{MODEL_PAGE_URL_PREFIX}{model_id}.md", cache_key=f"openai-model-{model_id}")
            for model_id in _indexed_model_ids(index)
        ]
        return [pricing, index, *pages]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        details = _model_details(documents[1:])
        models: dict[str, ModelPricing] = {}
        for model in _parse_flagship_standard_table(document):
            models[model.id] = model
        for table in extract_html_or_markdown_tables(document.content):
            for row in table:
                normalized_row = {_normalize_header(key): value for key, value in row.items()}
                model_name = normalized_row.get("model", "").strip()
                if not model_name or not _looks_like_token_pricing(normalized_row):
                    continue

                model_id = normalize_model_id(model_name)
                if model_id in models:
                    continue

                prices = PriceSet(
                    input=_price(normalized_row.get("input"), document, "Input"),
                    output=_price(normalized_row.get("output"), document, "Output"),
                    cache_read=_price(
                        normalized_row.get("cached input") or normalized_row.get("cached inputs"),
                        document,
                        "Cached Input",
                    ),
                    cache_write=None,
                    cache_write_long=None,
                    implicit_cache_read=None,
                )
                if prices.input is None and prices.output is None and prices.cache_read is None:
                    continue

                models[model_id] = ModelPricing(
                    id=model_id,
                    name=model_name,
                    aliases=[],
                    currency="USD",
                    prices=prices,
                    metadata={
                        "source_model_name": model_name,
                        "source_columns": {key: value for key, value in normalized_row.items() if value},
                    },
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
            models=[_with_details(model, details) for model in models.values()],
        )


def _indexed_model_ids(index: RawDocument) -> list[str]:
    model_ids = {match.group("id") for match in _MODEL_PAGE_LINK.finditer(index.content)}
    return sorted(model_ids - _NON_MODEL_PAGES)


def _model_details(documents: list[RawDocument]) -> dict[str, _ModelDetails]:
    details: dict[str, _ModelDetails] = {}
    for document in documents:
        if not document.url.startswith(MODEL_PAGE_URL_PREFIX) or document.url == MODELS_INDEX_URL:
            continue
        model_id = _MODEL_ID_LINE.search(document.content)
        section = _MODEL_DETAILS_SECTION.search(document.content)
        if model_id is None or section is None:
            raise ValueError(f"OpenAI model page {document.url} has no model ID or model details")
        body = section.group("body")
        modalities = _INPUT_MODALITIES_LINE.search(body)
        reasoning_efforts, default_reasoning_effort = _reasoning_efforts(document.content)
        details[normalize_model_id(model_id.group("id"))] = _ModelDetails(
            limits=ModelLimits(
                context_tokens=_line_token_count(_CONTEXT_WINDOW_LINE, body),
                max_input_tokens=_line_token_count(_MAX_INPUT_LINE, body),
                max_output_tokens=_line_token_count(_MAX_OUTPUT_LINE, body),
            ),
            input_modalities=map_modalities(modalities.group("value").split(", "), _MODALITIES) if modalities else None,
            reasoning_efforts=reasoning_efforts,
            default_reasoning_effort=default_reasoning_effort,
        )
    return details


def _reasoning_efforts(content: str) -> tuple[list[ReasoningEffort] | None, ReasoningEffort | None]:
    text = re.sub(r"\s+", " ", content)
    only = _ONLY_EFFORT_SENTENCE.search(text)
    if only is not None:
        efforts = parse_reasoning_efforts([only.group("value")])
        return efforts, efforts[0]
    for pattern in _EFFORT_SENTENCES:
        match = pattern.search(text)
        if match is None:
            continue
        values: list[str] = []
        default: str | None = None
        for item in _EFFORT_LIST_SEPARATOR.split(match.group("list").replace("`", "")):
            parsed = _EFFORT_ITEM.fullmatch(item.strip())
            if parsed is None:
                raise ValueError(f"unrecognized reasoning effort {item!r} in {match.group(0)!r}")
            values.append(parsed.group("value"))
            if parsed.group("default"):
                default = parsed.group("value")
        efforts = parse_reasoning_efforts(values)
        return efforts, parse_reasoning_efforts([default])[0] if default else None
    return None, None


def _line_token_count(pattern: re.Pattern[str], body: str) -> int | None:
    match = pattern.search(body)
    return parse_token_count(match.group("value")) if match else None


def _with_details(model: ModelPricing, details: dict[str, _ModelDetails]) -> ModelPricing:
    # Only models with their own page get official limits; dated snapshots on
    # the pricing page have no page of their own.
    for key in (model.id, *(normalize_model_id(alias) for alias in model.aliases)):
        if key in details:
            detail = details[key]
            return model.model_copy(
                update={
                    "limits": detail.limits,
                    "input_modalities": detail.input_modalities,
                    "reasoning_efforts": detail.reasoning_efforts,
                    "default_reasoning_effort": detail.default_reasoning_effort,
                }
            )
    return model


def _parse_flagship_standard_table(document: RawDocument) -> list[ModelPricing]:
    # Flagship models are published under Standard/Batch/Flex/Fast switchers that
    # share the same "short/long context" columns; the first such table is the
    # Standard tier, which is the rate card we export.
    for table in extract_html_or_markdown_tables(document.content):
        headers = {_normalize_header(header) for row in table for header in row}
        if {"model", "short context input", "long context input"} - headers:
            continue
        models: list[ModelPricing] = []
        for row in table:
            model = _flagship_model(row, document)
            if model is not None:
                models.append(model)
        return models
    return []


def _flagship_model(row: dict[str, str], document: RawDocument) -> ModelPricing | None:
    cells = {_normalize_header(key): value for key, value in row.items()}
    source_model_name = cells.get("model", "").strip()
    if not source_model_name:
        return None

    model_name, max_input_tokens = _strip_context_limit(source_model_name)
    long_context_min = (max_input_tokens + 1) if max_input_tokens is not None else _DEFAULT_LONG_CONTEXT_MIN_TOKENS
    prices = PriceSet(
        input=_short_long_price(cells.get("short context input"), cells.get("long context input"), document, "Input", long_context_min),
        output=_short_long_price(
            cells.get("short context output"), cells.get("long context output"), document, "Output", long_context_min
        ),
        cache_read=_short_long_price(
            cells.get("short context cached input"),
            cells.get("long context cached input"),
            document,
            "Cached Input",
            long_context_min,
        ),
        cache_write=_short_long_price(
            _cell(cells, _CACHE_WRITE_COLUMNS),
            _cell(cells, _LONG_CONTEXT_CACHE_WRITE_COLUMNS),
            document,
            "Cache Writes",
            long_context_min,
        ),
        cache_write_long=_short_long_price(
            _cell(cells, _CACHE_WRITE_LONG_COLUMNS),
            _cell(cells, _LONG_CONTEXT_CACHE_WRITE_LONG_COLUMNS),
            document,
            "Cache Writes (12h)",
            long_context_min,
        ),
        implicit_cache_read=None,
    )
    if (
        prices.input is None
        and prices.output is None
        and prices.cache_read is None
        and prices.cache_write is None
        and prices.cache_write_long is None
    ):
        return None

    has_long_context_rate = any(
        isinstance(price, TieredPrice)
        for price in (prices.input, prices.output, prices.cache_read, prices.cache_write, prices.cache_write_long)
    )
    return ModelPricing(
        id=normalize_model_id(model_name),
        name=model_name,
        aliases=[],
        currency="USD",
        prices=prices,
        metadata={
            "source_model_name": source_model_name,
            "source_table": "flagship_standard",
            **({"max_input_tokens": long_context_min - 1} if has_long_context_rate else {}),
        },
    )


def _cell(cells: dict[str, str], names: tuple[str, ...]) -> str | None:
    # Column headings drift between page revisions (for example the cache-write
    # columns gained explicit 30m/12h TTLs); the first accepted heading wins.
    for name in names:
        value = cells.get(name)
        if value is not None:
            return value
    return None


def _short_long_price(
    short_value: str | None,
    long_value: str | None,
    document: RawDocument,
    label: str,
    long_context_min: int,
) -> FlatPrice | TieredPrice | None:
    short_amount = _amount(short_value)
    if short_amount is None:
        return None
    long_amount = _amount(long_value)
    if long_amount is None or long_amount == short_amount:
        return FlatPrice(
            price=short_amount,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: ${short_amount} / 1M tokens",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=(
            f"{label}: ${short_amount} / 1M tokens for input context <{long_context_min} tokens; "
            f"${long_amount} / 1M tokens for longer context"
        ),
        tiers=[
            PriceTier(
                min_input_tokens=0,
                max_input_tokens=long_context_min - 1,
                price=short_amount,
            ),
            PriceTier(
                min_input_tokens=long_context_min,
                max_input_tokens=None,
                price=long_amount,
            ),
        ],
    )


def _amount(value: str | None) -> Decimal | None:
    if value is None:
        return None
    stripped = value.strip()
    if stripped in _MISSING_VALUES or "free" in stripped.lower():
        return None
    try:
        return parse_amount(stripped)
    except ValueError:
        return None


def _strip_context_limit(value: str) -> tuple[str, int | None]:
    match = re.search(r"\s*\(<\s*(?P<limit>\d+)\s*K\s+context\s+length\)", value, flags=re.I)
    if not match:
        return value.strip(), None
    max_input_tokens = int(match.group("limit")) * 1000 - 1
    model_name = value[: match.start()] + value[match.end() :]
    return model_name.strip(), max_input_tokens


def _normalize_header(value: str) -> str:
    return " ".join(value.lower().replace("\xa0", " ").split())


def _looks_like_token_pricing(row: dict[str, str]) -> bool:
    keys = set(row)
    return "model" in keys and bool(keys & {"input", "output", "cached input", "cached inputs"})


def _price(value: str | None, document: RawDocument, label: str) -> FlatPrice | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped or stripped in _MISSING_VALUES:
        return None
    try:
        amount = normalize_price_per_1m_tokens(parse_amount(stripped), stripped)
    except ValueError:
        return None
    if amount == Decimal("0") and "free" in stripped.lower():
        return None
    return FlatPrice(
        price=amount,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {stripped}",
    )
