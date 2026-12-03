from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from models_pricing.core.fetch import FetchError, RawDocument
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

MODELS_URL = "https://docs.x.ai/developers/models.md"
MODEL_PAGE_URL_PREFIX = "https://docs.x.ai/developers/models/"

_MISSING_VALUES = {"", "-", "—", "N/A"}

_MODEL_CELL_PATTERN = re.compile(r"^(?P<name>[^()]+?)\s*\((?P<condition>[^()]*)\)\s*$")
_CONDITION_PATTERN = re.compile(
    r"(?P<op><|<=|≥|>=|≤|>)\s*(?P<amount>[\d,]+)\s*(?P<scale>[kKmM]?)\s*prompt tokens",
    flags=re.I,
)
_MODEL_NAME_LINE = re.compile(r"^- \*\*Model name:\*\* `(?P<name>[^`]+)`$", flags=re.M)
_MODALITIES_LINE = re.compile(r"^- \*\*Modalities:\*\* (?P<input>.+?) → .+$", flags=re.M)
_CONTEXT_WINDOW_LINE = re.compile(r"^- \*\*Context window:\*\* (?P<value>.+)$", flags=re.M)
_REASONING_LINE = re.compile(r"^- \*\*Reasoning:\*\* (?P<value>Yes|No)$", flags=re.M)
_SUPPORTED_EFFORTS_LINE = re.compile(r"^- \*\*Reasoning efforts \(supported\):\*\* (?P<values>.+)$", flags=re.M)
_DEFAULT_EFFORT_LINE = re.compile(r"^- \*\*Reasoning efforts \(default\):\*\* `(?P<value>[^`]+)`$", flags=re.M)
_BACKTICKED = re.compile(r"`([^`]+)`")
_MODALITIES: dict[str, Modality] = {"text": "text", "image": "image", "video": "video", "audio": "audio"}
_PRICE_COLUMNS = {
    "input / 1m tokens": ("input", "Input"),
    "cached input / 1m tokens": ("cache_read", "Cached Input"),
    "output / 1m tokens": ("output", "Output"),
}


@dataclass(frozen=True)
class _ModelDetails:
    limits: ModelLimits
    input_modalities: list[Modality]
    reasoning_efforts: list[ReasoningEffort] | None
    default_reasoning_effort: ReasoningEffort | None


class Plugin:
    provider_id = "xai"
    provider_name = "xAI"
    homepage = "https://x.ai"
    models_dev_providers: tuple[str, ...] = ("xai",)
    sources = [
        PricingSource(url=MODELS_URL, description="xAI models documentation"),
        PricingSource(url=MODEL_PAGE_URL_PREFIX, description="xAI per-model documentation pages"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        document = context.fetch.get_text(MODELS_URL, cache_key="xai-models")
        pages: list[RawDocument] = []
        for name in _text_model_names(document):
            try:
                pages.append(
                    context.fetch.get_text(f"{MODEL_PAGE_URL_PREFIX}{name}.md", cache_key=f"xai-model-{name}")
                )
            except FetchError as exc:
                # Not every priced model has a docs page (grok-build-0.1 has
                # none); such models keep no official limits. Any other
                # failure still fails the plugin.
                if exc.status_code != 404:
                    raise
        return [document, *pages]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        details = _model_details(documents[1:])
        models: list[ModelPricing] = []
        for group in _group_model_rows(_text_pricing_table(document)):
            model = _model_from_group(group, document, details)
            if model is not None:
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


def _text_pricing_table(document: RawDocument) -> list[dict[str, str]]:
    for table in extract_html_or_markdown_tables(document.content):
        headers = {_normalize_header(header) for row in table for header in row}
        if "model" in headers and set(_PRICE_COLUMNS) & headers:
            return table
    return []


def _text_model_names(document: RawDocument) -> list[str]:
    return [group[0][0] for group in _group_model_rows(_text_pricing_table(document))]


def _model_details(documents: list[RawDocument]) -> dict[str, _ModelDetails]:
    details: dict[str, _ModelDetails] = {}
    for document in documents:
        name = _MODEL_NAME_LINE.search(document.content)
        modalities = _MODALITIES_LINE.search(document.content)
        context_window = _CONTEXT_WINDOW_LINE.search(document.content)
        if name is None or modalities is None or context_window is None:
            raise ValueError(f"xAI model page {document.url} lacks model name, modalities or context window")
        reasoning_efforts, default_reasoning_effort = _reasoning_efforts(document)
        details[name.group("name")] = _ModelDetails(
            limits=ModelLimits(context_tokens=parse_token_count(context_window.group("value"))),
            input_modalities=map_modalities(modalities.group("input").split(", "), _MODALITIES),
            reasoning_efforts=reasoning_efforts,
            default_reasoning_effort=default_reasoning_effort,
        )
    return details


def _reasoning_efforts(document: RawDocument) -> tuple[list[ReasoningEffort] | None, ReasoningEffort | None]:
    supported = _SUPPORTED_EFFORTS_LINE.search(document.content)
    default = _DEFAULT_EFFORT_LINE.search(document.content)
    if supported is not None:
        efforts = parse_reasoning_efforts(_BACKTICKED.findall(supported.group("values")))
        return efforts, parse_reasoning_efforts([default.group("value")])[0] if default else None
    reasoning = _REASONING_LINE.search(document.content)
    # A reasoning model page without an efforts line does not say whether
    # effort is adjustable (grok-4.20-multi-agent uses it for agent count).
    if reasoning is not None and reasoning.group("value") == "No":
        return [], None
    return None, None


def _group_model_rows(table: list[dict[str, str]]) -> list[list[tuple[str, str | None, dict[str, str]]]]:
    groups: list[list[tuple[str, str | None, dict[str, str]]]] = []
    for row in table:
        normalized = {_normalize_header(key): value for key, value in row.items()}
        name, condition = _parse_model_cell(normalized.get("model", ""))
        if not name:
            continue
        if groups and groups[-1][0][0] == name:
            groups[-1].append((name, condition, normalized))
        else:
            groups.append([(name, condition, normalized)])
    return groups


def _model_from_group(
    rows: list[tuple[str, str | None, dict[str, str]]],
    document: RawDocument,
    details: dict[str, _ModelDetails],
) -> ModelPricing | None:
    name = rows[0][0]
    parsed_kinds: dict[str, tuple[str, FlatPrice | TieredPrice | None]] = {}
    for column, (kind, label) in _PRICE_COLUMNS.items():
        parsed_kinds[kind] = (label, _price_from_rows(rows, column, document, label))
    if all(price is None for _, price in parsed_kinds.values()):
        return None

    metadata: dict[str, object] = {"source_model_name": name}
    detail = details.get(name)

    return ModelPricing(
        id=normalize_model_id(name),
        name=name,
        aliases=[],
        currency="USD",
        prices=PriceSet(
            input=parsed_kinds["input"][1],
            output=parsed_kinds["output"][1],
            cache_read=parsed_kinds["cache_read"][1],
            cache_write=None,
            cache_write_long=None,
            implicit_cache_read=None,
        ),
        limits=detail.limits if detail else ModelLimits(),
        input_modalities=detail.input_modalities if detail else None,
        reasoning_efforts=detail.reasoning_efforts if detail else None,
        default_reasoning_effort=detail.default_reasoning_effort if detail else None,
        metadata=metadata,
    )


def _price_from_rows(
    rows: list[tuple[str, str | None, dict[str, str]]],
    column: str,
    document: RawDocument,
    label: str,
) -> FlatPrice | TieredPrice | None:
    segments: list[tuple[int, int | None, Decimal, str]] = []
    for _, condition, cells in rows:
        amount = _amount(cells.get(column))
        if amount is None:
            continue
        min_tokens, max_tokens = _condition_bounds(condition)
        segments.append((min_tokens, max_tokens, amount, condition or ""))
    if not segments:
        return None
    if len(segments) == 1 and segments[0][1] is None and segments[0][0] == 0:
        amount = segments[0][2]
        return FlatPrice(
            price=amount,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: ${amount} / 1M tokens",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text="; ".join(
            f"{label}: ${amount} / 1M tokens ({condition})" for _, _, amount, condition in segments
        ),
        tiers=[
            PriceTier(
                min_input_tokens=min_tokens,
                max_input_tokens=max_tokens,
                price=amount,
            )
            for min_tokens, max_tokens, amount, _ in segments
        ],
    )


def _parse_model_cell(cell: str) -> tuple[str, str | None]:
    match = _MODEL_CELL_PATTERN.match(cell.strip())
    if not match:
        return cell.strip(), None
    return match.group("name").strip(), match.group("condition").strip()


def _condition_bounds(condition: str | None) -> tuple[int, int | None]:
    if condition is None:
        return 0, None
    match = _CONDITION_PATTERN.search(condition)
    if not match:
        raise ValueError(f"could not parse xAI pricing condition: {condition!r}")
    amount = int(match.group("amount").replace(",", ""))
    scale = match.group("scale").lower()
    if scale == "k":
        amount *= 1_000
    elif scale == "m":
        amount *= 1_000_000
    op = match.group("op")
    if op in {"<", "<="}:
        return 0, amount - 1 if op == "<" else amount
    if op in {">=", "≥"}:
        return amount, None
    if op in {"<=", "≤"}:
        return 0, amount
    return amount + 1, None


def _amount(value: str | None) -> Decimal | None:
    if value is None:
        return None
    stripped = value.strip()
    if stripped in _MISSING_VALUES:
        return None
    try:
        return parse_amount(stripped)
    except ValueError:
        return None


def _normalize_header(value: str) -> str:
    return " ".join(value.lower().replace("\xa0", " ").split())
