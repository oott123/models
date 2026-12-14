from __future__ import annotations

from bs4 import BeautifulSoup

from models_pricing.core.fetch import RawDocument
from models_pricing.core.html import extract_tables
from models_pricing.core.normalize import normalize_model_id, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PricingSource, ProviderPricing

PRICING_URL = "https://cursor.com/docs/models-and-pricing"

# cursor.com serves Markdown instead of HTML to non-browser user agents, so this
# plugin fetches the page with a browser-like Accept header (without
# text/plain) to reach the server-rendered pricing tables.
_FETCH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
# Every model table ("Included models", "Model pricing", "Older models") shares
# these columns; the plan comparison table on the same page does not.
_MODEL_TABLE_COLUMNS = {"Name", "Provider", "Input", "Cache write", "Cache read", "Output"}
_PRICE_COLUMNS = {
    "Input": "input",
    "Output": "output",
    "Cache read": "cache_read",
    "Cache write": "cache_write",
}
_MISSING_PRICE = "-"
# Promotional models list "Free" in every price column; the footnote carrying
# the post-promotion rates is prose, so a free price is left unset.
_FREE_PRICE = "Free"


class Plugin:
    provider_id = "cursor"
    provider_name = "Cursor"
    homepage = "https://cursor.com"
    models_dev_providers: tuple[str, ...] = ()
    sources = [
        PricingSource(url=PRICING_URL, description="Cursor models and pricing documentation"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(PRICING_URL, headers=_FETCH_HEADERS, cache_key="cursor-models-and-pricing")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        models: dict[str, ModelPricing] = {}
        for section, rows in _model_tables(document.content):
            for row in rows:
                model = _model_from_row(row, section, document)
                models.setdefault(model.id, model)
        if not models:
            raise ValueError("expected Cursor model pricing tables")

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


def _model_tables(content: str) -> list[tuple[str, list[dict[str, str]]]]:
    soup = BeautifulSoup(content, "html.parser")
    tables: list[tuple[str, list[dict[str, str]]]] = []
    for table in soup.find_all("table"):
        for rows in extract_tables(str(table)):
            if not rows or not _MODEL_TABLE_COLUMNS <= rows[0].keys():
                continue
            heading = table.find_previous(["h1", "h2", "h3", "h4"])
            tables.append((heading.get_text(" ", strip=True) if heading else "", rows))
    return tables


def _model_from_row(row: dict[str, str], section: str, document: RawDocument) -> ModelPricing:
    name = row["Name"]
    prices = {field: _price(row[column], document, column) for column, field in _PRICE_COLUMNS.items()}
    metadata: dict[str, object] = {
        "source_model_name": name,
        "source_provider": row["Provider"],
        "source_section": section,
    }
    if "US data residency" in row:
        metadata["us_data_residency"] = row["US data residency"] == "Yes"

    return ModelPricing(
        id=normalize_model_id(name),
        name=name,
        aliases=[],
        currency="USD",
        prices=PriceSet(**prices),
        metadata=metadata,
    )


def _price(value: str, document: RawDocument, label: str) -> FlatPrice | None:
    if value in (_MISSING_PRICE, _FREE_PRICE):
        return None
    return FlatPrice(
        price=parse_amount(value),
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {value} / 1M tokens",
    )
