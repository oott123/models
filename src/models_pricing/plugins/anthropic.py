from __future__ import annotations

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, normalize_price_per_1m_tokens, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PricingSource, ProviderPricing
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://platform.claude.com/docs/en/about-claude/pricing.md"


class Plugin:
    provider_id = "anthropic"
    provider_name = "Anthropic"
    homepage = "https://www.anthropic.com"
    sources = [
        PricingSource(url=PRICING_URL, description="Anthropic Claude pricing documentation"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(PRICING_URL, cache_key="anthropic-pricing")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        models: dict[str, ModelPricing] = {}
        for table in extract_html_or_markdown_tables(document.content):
            for row in table:
                normalized_row = {_normalize_header(key): value for key, value in row.items()}
                model_name = normalized_row.get("model", "").strip()
                if not model_name or "base input tokens" not in normalized_row:
                    continue

                model_id = normalize_model_id(model_name)
                prices = PriceSet(
                    input=_price(normalized_row.get("base input tokens"), document, "Base Input Tokens"),
                    output=_price(normalized_row.get("output tokens"), document, "Output Tokens"),
                    cache_read=_price(
                        normalized_row.get("cache hits & refreshes")
                        or normalized_row.get("cache hits")
                        or normalized_row.get("cache read"),
                        document,
                        "Cache Hits & Refreshes",
                    ),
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
            models=list(models.values()),
        )


def _normalize_header(value: str) -> str:
    return " ".join(value.lower().replace("\xa0", " ").split())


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
