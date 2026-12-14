from __future__ import annotations

import re
from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import map_modalities, normalize_model_id, parse_reasoning_efforts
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

# The pricing page is a Google AI Studio docs page that ships its content as a
# Markdown export; the `.md.txt` suffix returns that Markdown for any Accept
# header.
PRICING_URL = "https://ai.google.dev/gemini-api/docs/pricing.md.txt"
MODELS_URL = "https://ai.google.dev/gemini-api/docs/models.md.txt"
MODEL_PAGE_URL_PREFIX = "https://ai.google.dev/gemini-api/docs/models/"
THINKING_URL = "https://ai.google.dev/gemini-api/docs/thinking.md.txt"
_MODEL_PAGE_LINK = re.compile(r"\]\(/docs/models/(?P<slug>[\w.-]+)\)")

# The thinking guide tabulates thinking_level per model; "Default Thinking" is
# "On (<level>)", or "Off" when the model does not think unless asked.
_THINKING_TABLE_COLUMNS = {"Model", "Default Thinking", "Levels Supported"}
_DEFAULT_THINKING_ON = re.compile(r"On \((?P<level>[a-z]+)\)")

# Model pages describe each model code in a property table. Older pages state
# "Input token limit" / "Output token limit"; newer ones state a unified
# context window and a "Max output" whose first figure is the default
# synchronous limit (the larger long-decode limit needs an opt-in).
_MODEL_CODE = re.compile(r"Model code.*?`(?P<id>[^`]+)`")
_INPUTS = re.compile(r"\*\*Inputs?\*\* (?P<value>.*?) \*\*Output\*\*")
_LIMIT_LABELS = (
    ("Input token limit", "max_input_tokens"),
    ("Output token limit", "max_output_tokens"),
    ("Context window (unified input and output token limit)", "context_tokens"),
    ("Max output", "max_output_tokens"),
)
_PARENTHETICAL = re.compile(r"\s*\([^)]*\)")
_MARKDOWN_LINK = re.compile(r"\[(?P<text>[^\]]*)\]\([^)]*\)")
_MODALITY_SEPARATOR = re.compile(r",\s*(?:and\s+)?|\s+and\s+")
_MODALITIES: dict[str, Modality] = {
    "text": "text",
    "image": "image",
    "images": "image",
    "video": "video",
    "audio": "audio",
    "pdf": "pdf",
    # Gemini 4 pages list "Documents (PDF, Office, OpenDocument)"; PDF is the
    # only document modality in the schema.
    "documents": "pdf",
    # Live API transcription models take "Streaming audio (raw 16-bit PCM)".
    "streaming audio": "audio",
    # Genie world models take a starting frame described by its aspect ratio.
    "16:9 reference image": "image",
}
# Genie world models also list user controls as inputs; they are not content
# modalities.
_CONTROL_INPUTS = {"keyboard", "camera controls"}

# Each model family is one `## ` section whose heading carries an `{% id=... %}`
# marker and whose body lists the model ids as inline-code links.
_SECTION_MARKER = re.compile(r"\{%.*?%\}")
_MODEL_LINK = re.compile(r"\[`(?P<id>[^`]+)`\]\(/docs/models/[^)]*\)")
_TABLE_BLOCK = re.compile(r"\{% table %\}(?P<body>.*?)\{% /table %\}", re.S)
_TAB_BLOCK = re.compile(r'\{% tab title="(?P<title>[^"]+)" %\}(?P<body>.*?)\{% /tab %\}', re.S)
_TABLE_ROW_SEPARATOR = re.compile(r"^\s*---\s*$", re.M)

# The section body up to the first of these markers holds the model links; later
# prose and tables can reference other models.
_SECTION_BODY_MARKERS = ("{% hr /%}", "{% table %}", "{% tabs %}")

# Only the Standard tab is exported: Batch/Flex are discounted and Priority is a
# premium service tier, and the export schema carries a single price per kind.
# A few families (Live audio, Veo, Lyria, Gemma) have no selector and a single
# bare table whose only paid column is the Standard price.
_STANDARD_TIER = "standard"

# Table row label prefix -> export price kind. Longest labels first so the
# "text input price" of embedding models is not swallowed by "input price".
_PRICE_LABELS = (
    ("text input price", "input"),
    ("input price", "input"),
    ("output price", "output"),
    ("context caching price", "cache_read"),
)

_MISSING_VALUES = {
    "",
    "-",
    "—",
    "n/a",
    "not available",
    "free of charge",
    "not supported",
    "yes",
    "no",
}

# Cells that price generated media by the image/frame/second/minute/request
# rather than by token; those per-unit rates must not be read as a per-1M-token
# price. "$0.50 (text / image / video)" is token pricing and does not match.
_MEDIA_UNIT = re.compile(
    r"per\s+(?:image|images|frame|frames|second|seconds|sec|min|minute|minutes|hour|hours|song|request|requests"
    r"|[\d.]+\s*(?:k|s|sec|min|minutes?|hours?))",
    re.I,
)
_AMOUNT = re.compile(r"\$([\d,]+(?:\.\d+)?)")
# Some tier rows omit the trailing "tokens" (e.g. "$18.00, prompts > 200k"),
# so the suffix is optional.
_TIER_QUALIFIER = re.compile(
    r"prompts\s*(?P<op><|<=|>|>=|≤|≥)\s*(?P<amount>[\d.,]+)\s*(?P<scale>[kKmM]?)\s*(?:tokens?)?",
    re.I,
)


class Plugin:
    provider_id = "google"
    provider_name = "Google"
    homepage = "https://ai.google.dev"
    models_dev_providers: tuple[str, ...] = ("google",)
    sources = [
        PricingSource(url=PRICING_URL, description="Gemini Developer API pricing page"),
        PricingSource(url=MODELS_URL, description="Gemini Developer API models overview"),
        PricingSource(url=THINKING_URL, description="Gemini Developer API thinking guide"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        pricing = context.fetch.get_text(PRICING_URL, cache_key="google-pricing")
        index = context.fetch.get_text(MODELS_URL, cache_key="google-models")
        pages = [
            context.fetch.get_text(f"{MODEL_PAGE_URL_PREFIX}{slug}.md.txt", cache_key=f"google-model-{slug}")
            for slug in _model_page_slugs(index.content)
        ]
        thinking = context.fetch.get_text(THINKING_URL, cache_key="google-thinking")
        return [pricing, index, thinking, *pages]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = next(document for document in documents if document.url == PRICING_URL)
        pages = [document for document in documents if document.url.startswith(MODEL_PAGE_URL_PREFIX)]
        models: list[ModelPricing] = []
        for name, body in _sections(document.content):
            table = _standard_table(body)
            if table is None:
                continue
            prices = _prices_from_table(table, document)
            if not any((prices.input, prices.output, prices.cache_read)):
                continue
            for model_id in _model_ids(body):
                models.append(
                    ModelPricing(
                        id=model_id,
                        name=name,
                        aliases=[],
                        currency="USD",
                        prices=prices,
                        metadata={"source_model_name": name},
                    )
                )
        if pages:
            models = _with_model_page_details(models, pages)
        thinking = next((document for document in documents if document.url == THINKING_URL), None)
        if thinking is not None:
            levels = _thinking_levels(thinking)
            models = [
                model.model_copy(
                    update={
                        "reasoning_efforts": levels[model_id][0],
                        "default_reasoning_effort": levels[model_id][1],
                    }
                )
                if (model_id := normalize_model_id(model.id)) in levels
                else model
                for model in models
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


def _model_page_slugs(index: str) -> list[str]:
    return list(dict.fromkeys(match.group("slug") for match in _MODEL_PAGE_LINK.finditer(index)))


def _thinking_levels(document: RawDocument) -> dict[str, tuple[list[ReasoningEffort], ReasoningEffort | None]]:
    levels: dict[str, tuple[list[ReasoningEffort], ReasoningEffort | None]] = {}
    for table in extract_html_or_markdown_tables(document.content):
        for row in table:
            if not _THINKING_TABLE_COLUMNS <= row.keys():
                continue
            efforts = parse_reasoning_efforts(level.strip() for level in row["Levels Supported"].split(","))
            default_thinking = row["Default Thinking"].strip()
            on = _DEFAULT_THINKING_ON.fullmatch(default_thinking)
            if on is None and default_thinking != "Off":
                raise ValueError(f"unrecognized Gemini default thinking {default_thinking!r}")
            default = parse_reasoning_efforts([on.group("level")])[0] if on else None
            levels[normalize_model_id(row["Model"].strip())] = (efforts, default)
    if not levels:
        raise ValueError("expected Gemini thinking table with Model / Default Thinking / Levels Supported columns")
    return levels


def _with_model_page_details(models: list[ModelPricing], pages: list[RawDocument]) -> list[ModelPricing]:
    # Pages also cover unpriced models (e.g. Genie world-model controls) whose
    # property wording does not fit the schema, so only priced codes are parsed.
    priced = {normalize_model_id(model.id) for model in models}
    details: dict[str, tuple[ModelLimits, list[Modality] | None]] = {}
    for page in pages:
        for _name, body in _sections(page.content):
            flat = " ".join(_SECTION_MARKER.sub("", body).split())
            code = _MODEL_CODE.search(flat)
            if code is None or normalize_model_id(code.group("id")) not in priced:
                continue
            details[normalize_model_id(code.group("id"))] = (_model_limits(flat), _input_modalities(flat))

    enriched: list[ModelPricing] = []
    for model in models:
        detail = details.get(normalize_model_id(model.id))
        if detail is not None:
            model = model.model_copy(update={"limits": detail[0], "input_modalities": detail[1]})
        enriched.append(model)
    return enriched


def _model_limits(flat: str) -> ModelLimits:
    limits: dict[str, int | None] = {}
    for label, field in _LIMIT_LABELS:
        marker = f"**{label}**"
        if marker not in flat:
            continue
        match = re.compile(re.escape(marker) + r"\s*(?P<amount>\d[\d,]*)").search(flat)
        if match is None:
            raise ValueError(f"no token count after Gemini {label!r}")
        amount = int(match.group("amount").replace(",", ""))
        # A zero limit (e.g. Gemini Decision answers fixed options) means the
        # model publishes no token limit for that side.
        limits[field] = amount or None
    return ModelLimits(**limits)


def _input_modalities(flat: str) -> list[Modality] | None:
    match = _INPUTS.search(flat)
    if match is None:
        return None
    value = _PARENTHETICAL.sub("", _MARKDOWN_LINK.sub(r"\g<text>", match.group("value")))
    words = (word.strip().lower() for word in _MODALITY_SEPARATOR.split(value))
    return map_modalities((word for word in words if word not in _CONTROL_INPUTS), _MODALITIES)


def _sections(markdown: str) -> list[tuple[str, str]]:
    lines = markdown.split("\n")
    sections: list[tuple[str, str]] = []
    start: int | None = None
    for index, line in enumerate(lines):
        if not line.startswith("## "):
            continue
        if start is not None:
            sections.append((_section_name(lines[start]), "\n".join(lines[start:index])))
        start = index
    if start is not None:
        sections.append((_section_name(lines[start]), "\n".join(lines[start:])))
    return sections


def _section_name(heading: str) -> str:
    return _SECTION_MARKER.sub("", heading[3:]).strip()


def _model_ids(body: str) -> list[str]:
    stop = len(body)
    for marker in _SECTION_BODY_MARKERS:
        index = body.find(marker)
        if index != -1:
            stop = min(stop, index)
    ids: list[str] = []
    for match in _MODEL_LINK.finditer(body[:stop]):
        model_id = match.group("id")
        if model_id not in ids:
            ids.append(model_id)
    return ids


def _standard_table(body: str) -> str | None:
    tabs = _TAB_BLOCK.search(body)
    if tabs is not None:
        for tab in _TAB_BLOCK.finditer(body):
            if tab.group("title").strip().lower() != _STANDARD_TIER:
                continue
            table = _TABLE_BLOCK.search(tab.group("body"))
            return table.group(0) if table is not None else None
        return None
    table = _TABLE_BLOCK.search(body)
    return table.group(0) if table is not None else None


def _prices_from_table(table: str, document: RawDocument) -> PriceSet:
    prices: dict[str, FlatPrice | TieredPrice] = {}
    rows = _table_rows(table)
    for cells in rows[1:]:
        if len(cells) < 2:
            continue
        label = cells[0]
        kind = _price_kind(label)
        if kind is None or kind in prices:
            continue
        price = _price(_cell_lines(cells[-1]), document, label)
        if price is not None:
            prices[kind] = price
    return PriceSet(
        input=prices.get("input"),
        output=prices.get("output"),
        cache_read=prices.get("cache_read"),
        cache_write=None,
        cache_write_long=None,
        implicit_cache_read=None,
    )


def _table_rows(table: str) -> list[list[str]]:
    body = _TABLE_BLOCK.search(table)
    if body is None:
        return []
    rows: list[list[str]] = []
    for chunk in _TABLE_ROW_SEPARATOR.split(body.group("body")):
        cells = _row_cells(chunk)
        if cells:
            rows.append(cells)
    return rows


def _row_cells(chunk: str) -> list[str]:
    cells: list[str] = []
    for line in chunk.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("* "):
            cells.append(stripped[2:].strip())
        elif cells:
            cells[-1] = f"{cells[-1]}\n{stripped}"
    return cells


def _cell_lines(value: str) -> list[str]:
    return [line.strip() for line in value.split("\n") if line.strip()]


def _price_kind(label: str) -> str | None:
    lowered = label.lower()
    for prefix, kind in _PRICE_LABELS:
        if lowered.startswith(prefix):
            return kind
    return None


def _price(lines: list[str], document: RawDocument, label: str) -> FlatPrice | TieredPrice | None:
    segments = [(bounds, amount, text) for bounds, amount, text in (_segment(line) for line in lines) if amount is not None]
    if not segments:
        return None

    tiered = [segment for segment in segments if segment[0] is not None]
    if not tiered:
        # Several modality variants (e.g. text vs audio) but no token-count
        # qualifier: the export keeps one price per kind, so report the first.
        return FlatPrice(
            price=segments[0][1],
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {segments[0][2]}",
        )
    if len(tiered) != len(segments):
        # Mixed qualified/unqualified rows within one price kind would produce
        # overlapping tiers; keep the qualified tiers and drop the rest.
        segments = tiered

    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: " + "; ".join(text for _, _, text in segments),
        tiers=[PriceTier(min_input_tokens=bounds[0], max_input_tokens=bounds[1], price=amount) for bounds, amount, _ in segments],
    )


def _segment(line: str) -> tuple[tuple[int, int | None] | None, Decimal | None, str]:
    amount = _token_amount(line)
    if amount is None:
        return None, None, line
    return _tier_bounds(line), amount, line


def _token_amount(line: str) -> Decimal | None:
    lowered = line.strip().lower()
    if lowered in _MISSING_VALUES:
        return None
    # "Context caching price" combines the token rate with a separate hourly
    # storage fee that is not a per-token price.
    if "storage price" in lowered:
        return None
    if _MEDIA_UNIT.search(line):
        return None
    match = _AMOUNT.search(line)
    if match is None:
        return None
    return Decimal(match.group(1).replace(",", ""))


def _tier_bounds(line: str) -> tuple[int, int | None] | None:
    match = _TIER_QUALIFIER.search(line)
    if match is None:
        return None
    amount = Decimal(match.group("amount").replace(",", ""))
    scale = {"k": 1000, "m": 1000000}.get(match.group("scale").lower(), 1)
    tokens = int(amount * scale)
    operator = match.group("op")
    if operator in {"<=", "≤"}:
        return 0, tokens
    if operator == "<":
        return 0, tokens - 1
    if operator in {">=", "≥"}:
        return tokens, None
    return tokens + 1, None
