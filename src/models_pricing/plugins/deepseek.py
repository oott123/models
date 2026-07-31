from __future__ import annotations

from bs4 import BeautifulSoup

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PricingSource, ProviderPricing

PRICING_URL = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing"

_PRICE_ROW_LABELS = (
    ("百万tokens输入（缓存命中）", "cache_read", "Cached Input"),
    ("百万tokens输入（缓存未命中）", "input", "Input"),
    ("百万tokens输出", "output", "Output"),
)

_DETAIL_ROW_LABELS = {"模型版本": "model_version", "上下文长度": "context_length", "输出长度": "max_output_length"}


class Plugin:
    provider_id = "deepseek"
    provider_name = "DeepSeek"
    homepage = "https://www.deepseek.com"
    sources = [
        PricingSource(url=PRICING_URL, description="DeepSeek API pricing page（模型 & 价格）"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(PRICING_URL, cache_key="deepseek-pricing")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        models = _models_from_page(document)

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


def _models_from_page(document: RawDocument) -> list[ModelPricing]:
    soup = BeautifulSoup(document.content, "html.parser")
    for table in soup.find_all("table"):
        rows = [
            [(cell.get_text(" ", strip=True), int(cell.get("colspan", 1))) for cell in tr.find_all(["td", "th"])]
            for tr in table.find_all("tr")
        ]
        header = next((cells for cells in rows if cells and cells[0][0] == "模型"), None)
        if header is None:
            continue

        model_names = _expand(header[1:])
        prices_by_model: list[dict[str, FlatPrice]] = [{} for _ in model_names]
        details_by_model: list[dict[str, str]] = [{} for _ in model_names]
        for cells in rows:
            price_hit = next(
                (
                    (index, kind, english_label)
                    for index, (text, _span) in enumerate(cells)
                    for label, kind, english_label in _PRICE_ROW_LABELS
                    if text.startswith(label)
                ),
                None,
            )
            if price_hit is not None:
                label_index, kind, english_label = price_hit
                for model_index, value in enumerate(_expand(cells[label_index + 1 :])[: len(model_names)]):
                    price = _price(value, document, english_label)
                    if price is not None:
                        prices_by_model[model_index][kind] = price
                continue
            if cells and cells[0][0] in _DETAIL_ROW_LABELS:
                key = _DETAIL_ROW_LABELS[cells[0][0]]
                for model_index, value in enumerate(_expand(cells[1:])[: len(model_names)]):
                    details_by_model[model_index][key] = value

        return [
            ModelPricing(
                id=normalize_model_id(name),
                name=name,
                aliases=[],
                currency="CNY",
                prices=PriceSet(
                    input=prices.get("input"),
                    output=prices.get("output"),
                    cache_read=prices.get("cache_read"),
                    cache_write=None,
                    cache_write_long=None,
                    implicit_cache_read=None,
                ),
                metadata={"source_model_name": name, **details},
            )
            for name, prices, details in zip(model_names, prices_by_model, details_by_model)
            if prices
        ]
    return []


def _expand(cells: list[tuple[str, int]]) -> list[str]:
    return [text for text, span in cells for _ in range(span)]


def _price(value: str, document: RawDocument, label: str) -> FlatPrice | None:
    stripped = value.strip()
    if not stripped or stripped in {"-", "—"}:
        return None
    try:
        amount = parse_amount(stripped)
    except ValueError:
        return None
    return FlatPrice(
        price=amount,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {stripped} / 1M tokens",
    )
