from __future__ import annotations

import re
from bs4 import BeautifulSoup

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, normalize_price_per_1m_tokens, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PricingSource, ProviderPricing
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://platform.claude.com/docs/en/about-claude/pricing.md"
OPUS_URL = "https://www.anthropic.com/claude/opus"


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
        for document in documents:
            for table in extract_html_or_markdown_tables(document.content):
                for row in table:
                    normalized_row = {_normalize_header(key): value for key, value in row.items()}
                    source_model_name = normalized_row.get("model", "").strip()
                    if not source_model_name or "base input tokens" not in normalized_row:
                        continue

                    model_name = _clean_model_name(source_model_name)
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


def _normalize_header(value: str) -> str:
    return " ".join(value.lower().replace("\xa0", " ").split())


def _cache_read_price(normalized_row: dict[str, str], document: RawDocument) -> FlatPrice | None:
    # The docs table has carried "Cache Hits & Refreshes", "Cache Hits" and
    # "Cache Hits and refreshes" for this column; match the prefix so a rewording
    # cannot silently drop the cache read price.
    for header, value in normalized_row.items():
        if header.startswith("cache hits"):
            return _price(value, document, "Cache Hits & Refreshes")
    return _price(normalized_row.get("cache read"), document, "Cache Hits & Refreshes")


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
