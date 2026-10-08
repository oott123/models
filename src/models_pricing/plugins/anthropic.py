from __future__ import annotations

import re
from decimal import Decimal

from bs4 import BeautifulSoup

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, normalize_price_per_1m_tokens, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PriceTier, PricingSource, ProviderPricing, TieredPrice
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://platform.claude.com/docs/en/about-claude/pricing.md"
OPUS_URL = "https://www.anthropic.com/claude/opus"

# The docs list prompt-length-dependent models (Claude Haiku 5.5) as two rows
# such as "Claude Haiku 5.5 (for prompts up to 100,000 tokens)" and
# "... (for prompts over 100,000 tokens)"; they are one model priced by input
# length, so the rows are merged into a single tiered entry.
_PROMPT_LENGTH_SUFFIX = re.compile(
    r"\s*\(?\s*for prompts (?P<kind>up to|over) (?P<limit>\d[\d,]*) tokens\s*\)?",
    flags=re.IGNORECASE,
)


class Plugin:
    provider_id = "anthropic"
    provider_name = "Anthropic"
    homepage = "https://www.anthropic.com"
    sources = [
        PricingSource(url=PRICING_URL, description="Anthropic Claude pricing documentation"),
        PricingSource(url=OPUS_URL, description="Anthropic Claude Opus model page"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [
            context.fetch.get_text(PRICING_URL, cache_key="anthropic-pricing"),
            context.fetch.get_text(OPUS_URL, cache_key="anthropic-opus"),
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        models: dict[str, ModelPricing] = {}
        tiered_rows: dict[str, list[tuple[tuple[int, int | None], dict[str, str], str]]] = {}
        tiered_documents: dict[str, RawDocument] = {}
        for document in documents:
            for table in extract_html_or_markdown_tables(document.content):
                for row in table:
                    normalized_row = {_normalize_header(key): value for key, value in row.items()}
                    source_model_name = normalized_row.get("model", "").strip()
                    if not source_model_name or "base input tokens" not in normalized_row:
                        continue

                    model_name, prompt_bounds = _split_prompt_length_suffix(source_model_name)
                    if prompt_bounds is not None:
                        tiered_documents.setdefault(model_name, document)
                        tiered_rows.setdefault(model_name, []).append((prompt_bounds, normalized_row, source_model_name))
                        continue

                    model_id = normalize_model_id(model_name)
                    prices = PriceSet(
                        input=_price(normalized_row.get("base input tokens"), document, "Base Input Tokens"),
                        output=_price(normalized_row.get("output tokens"), document, "Output Tokens"),
                        cache_read=_cache_read_price(normalized_row, document),
                        cache_write=_price(normalized_row.get("5m cache writes"), document, "5m Cache Writes"),
                        cache_write_long=_price(normalized_row.get("1h cache writes"), document, "1h Cache Writes"),
                        implicit_cache_read=None,
                    )
                    if prices.input is None and prices.output is None:
                        continue

                    models[model_id] = ModelPricing(
                        id=model_id,
                        name=model_name,
                        aliases=[],
                        currency="USD",
                        prices=prices,
                        metadata={
                            "source_model_name": source_model_name,
                            "source_columns": {key: value for key, value in normalized_row.items() if value},
                            **({"deprecated": True} if _is_deprecated(source_model_name) else {}),
                        },
                    )
            _parse_opus_page(models, document)

        for model_name, rows in tiered_rows.items():
            merged = _merge_prompt_length_rows(model_name, rows, tiered_documents[model_name])
            if merged is not None:
                models[merged.id] = merged

        document = documents[0]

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


def _split_prompt_length_suffix(source_model_name: str) -> tuple[str, tuple[int, int | None] | None]:
    cleaned = _clean_model_name(source_model_name)
    match = _PROMPT_LENGTH_SUFFIX.search(cleaned)
    if not match:
        return cleaned, None
    limit = int(match.group("limit").replace(",", ""))
    if match.group("kind").lower() == "up to":
        # "up to N tokens" is inclusive: the tier closes at N.
        bounds: tuple[int, int | None] = (0, limit)
    else:
        # "over N tokens" starts at N + 1 and is unbounded.
        bounds = (limit + 1, None)
    return cleaned[: match.start()].strip(), bounds


def _merge_prompt_length_rows(
    model_name: str,
    rows: list[tuple[tuple[int, int | None], dict[str, str], str]],
    document: RawDocument,
) -> ModelPricing | None:
    rows.sort(key=lambda item: item[0][0])

    def tiers_for(value_of) -> list[tuple[int, int | None, Decimal]]:
        collected: list[tuple[int, int | None, Decimal]] = []
        for bounds, normalized_row, _ in rows:
            amount = _amount(value_of(normalized_row))
            if amount is not None:
                collected.append((bounds[0], bounds[1], amount))
        return collected

    prices = PriceSet(
        input=_price_from_tiers(tiers_for(lambda row: row.get("base input tokens")), document, "Base Input Tokens"),
        output=_price_from_tiers(tiers_for(lambda row: row.get("output tokens")), document, "Output Tokens"),
        cache_read=_price_from_tiers(tiers_for(_cache_read_value), document, "Cache Hits & Refreshes"),
        cache_write=_price_from_tiers(tiers_for(lambda row: row.get("5m cache writes")), document, "5m Cache Writes"),
        cache_write_long=_price_from_tiers(tiers_for(lambda row: row.get("1h cache writes")), document, "1h Cache Writes"),
        implicit_cache_read=None,
    )
    if prices.input is None and prices.output is None:
        return None

    return ModelPricing(
        id=normalize_model_id(model_name),
        name=model_name,
        aliases=[],
        currency="USD",
        prices=prices,
        metadata={
            "source_model_name": ", ".join(source_name for _, _, source_name in rows),
            "source_columns": [
                {key: value for key, value in normalized_row.items() if value}
                for _, normalized_row, _ in rows
            ],
            "tiered_by_prompt_length": True,
        },
    )


def _price_from_tiers(
    collected: list[tuple[int, int | None, Decimal]],
    document: RawDocument,
    label: str,
) -> FlatPrice | TieredPrice | None:
    if not collected:
        return None
    if len(collected) == 1 or len({amount for _, _, amount in collected}) == 1:
        return FlatPrice(
            price=collected[0][2],
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {', '.join(f'${amount} / MTok' for _, _, amount in collected)}",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: tiered by prompt length",
        basis="input_tokens",
        tiers=[
            PriceTier(min_input_tokens=min_tokens, max_input_tokens=max_tokens, price=amount)
            for min_tokens, max_tokens, amount in collected
        ],
    )


def _normalize_header(value: str) -> str:
    return " ".join(value.lower().replace("\xa0", " ").split())


def _cache_read_value(normalized_row: dict[str, str]) -> str | None:
    # The docs table has carried "Cache Hits & Refreshes", "Cache Hits" and
    # "Cache Hits and refreshes" for this column; match the prefix so a rewording
    # cannot silently drop the cache read price.
    for header, value in normalized_row.items():
        if header.startswith("cache hits"):
            return value
    return normalized_row.get("cache read")


def _cache_read_price(normalized_row: dict[str, str], document: RawDocument) -> FlatPrice | None:
    return _price(_cache_read_value(normalized_row), document, "Cache Hits & Refreshes")


def _amount(value: str | None) -> Decimal | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped or stripped in {"-", "—", "N/A"}:
        return None
    try:
        return normalize_price_per_1m_tokens(parse_amount(stripped), stripped)
    except ValueError:
        return None


def _clean_model_name(value: str) -> str:
    cleaned = re.sub(r"\s*\(\[deprecated\]\([^)]+\)\)", "", value)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    return " ".join(cleaned.split())


def _is_deprecated(value: str) -> bool:
    # The table has labelled withdrawn models as both "deprecated" and
    # "retired"; either wording means the model is no longer generally served.
    lowered = value.lower()
    return "deprecated" in lowered or "retired" in lowered


def _parse_opus_page(models: dict[str, ModelPricing], document: RawDocument) -> None:
    if "anthropic.com/claude/opus" not in document.url:
        return
    text = " ".join(BeautifulSoup(document.content, "html.parser").get_text(" ").split())
    match = re.search(
        r"Claude Opus 5.*?starts at \$(?P<input>\d+(?:\.\d+)?) per million input tokens and \$(?P<output>\d+(?:\.\d+)?) per million output tokens",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return
    model_name = "Claude Opus 5"
    model_id = normalize_model_id(model_name)
    if model_id in models:
        # The pricing.md table already carries the full price set (input,
        # output, and cache tiers); the Opus landing page only states the
        # base input/output rates, so it must not overwrite richer data.
        return
    models[model_id] = ModelPricing(
        id=model_id,
        name=model_name,
        aliases=[],
        currency="USD",
        prices=PriceSet(
            input=_price(f"${match.group('input')} / MTok", document, "Base Input Tokens"),
            output=_price(f"${match.group('output')} / MTok", document, "Output Tokens"),
        ),
        metadata={"source_model_name": model_name, "source_text": match.group(0)},
    )


def _price(value: str | None, document: RawDocument, label: str) -> FlatPrice | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped or stripped in {"-", "—", "N/A"}:
        return None
    try:
        amount = normalize_price_per_1m_tokens(parse_amount(stripped), stripped)
    except ValueError:
        return None
    return FlatPrice(
        price=amount,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {stripped}",
    )
