from __future__ import annotations

import re
from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PriceTier, PricingSource, ProviderPricing, TieredPrice
from models_pricing.plugins._table import extract_html_or_markdown_tables

MODELS_URL = "https://docs.x.ai/developers/models.md"

_MISSING_VALUES = {"", "-", "—", "N/A"}

_MODEL_CELL_PATTERN = re.compile(r"^(?P<name>[^()]+?)\s*\((?P<condition>[^()]*)\)\s*$")
_CONDITION_PATTERN = re.compile(
    r"(?P<op><|<=|≥|>=|≤|>)\s*(?P<amount>[\d,]+)\s*(?P<scale>[kKmM]?)\s*prompt tokens",
    flags=re.I,
)
_PRICE_COLUMNS = {
    "input / 1m tokens": ("input", "Input"),
    "cached input / 1m tokens": ("cache_read", "Cached Input"),
    "output / 1m tokens": ("output", "Output"),
}


class Plugin:
    provider_id = "xai"
    provider_name = "xAI"
    homepage = "https://x.ai"
    sources = [
        PricingSource(url=MODELS_URL, description="xAI models documentation"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(MODELS_URL, cache_key="xai-models")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        models: list[ModelPricing] = []
        for table in extract_html_or_markdown_tables(document.content):
            headers = {_normalize_header(header) for row in table for header in row}
            if "model" not in headers or not (set(_PRICE_COLUMNS) & headers):
                continue
            for group in _group_model_rows(table):
                model = _model_from_group(group, document)
                if model is not None:
                    models.append(model)
            break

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
) -> ModelPricing | None:
    name = rows[0][0]
    parsed_kinds: dict[str, tuple[str, FlatPrice | TieredPrice | None]] = {}
    for column, (kind, label) in _PRICE_COLUMNS.items():
        parsed_kinds[kind] = (label, _price_from_rows(rows, column, document, label))
    if all(price is None for _, price in parsed_kinds.values()):
        return None

    metadata: dict[str, object] = {"source_model_name": name}
    context_window = _parse_context_window(rows[0][2].get("context", ""))
    if context_window is not None:
        metadata["context_window_tokens"] = context_window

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


def _parse_context_window(value: str) -> int | None:
    match = re.fullmatch(r"(?P<amount>\d+(?:\.\d+)?)\s*(?P<scale>[kKmM])", value.strip())
    if not match:
        return None
    scale = 1_000 if match.group("scale").lower() == "k" else 1_000_000
    return int(Decimal(match.group("amount")) * scale)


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
