from __future__ import annotations

from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PricingSource, ProviderPricing
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://platform.minimaxi.com/docs/guides/pricing-paygo.md"


class Plugin:
    provider_id = "minimax"
    provider_name = "MiniMax"
    homepage = "https://platform.minimaxi.com"
    sources = [
        PricingSource(url=PRICING_URL, description="MiniMax pay-as-you-go pricing documentation"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(PRICING_URL, cache_key="minimax-pricing-paygo")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        tables = extract_html_or_markdown_tables(_text_section(document.content))
        models: list[ModelPricing] = []
        for table in tables:
            if not _is_text_pricing_table(table):
                continue
            models.extend(_models_from_table(table, document))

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


def _text_section(content: str) -> str:
    start = content.find("## 文本")
    if start == -1:
        return content
    end = content.find("## 语音", start)
    return content[start:end] if end != -1 else content[start:]


def _is_text_pricing_table(table: list[dict[str, str]]) -> bool:
    if not table:
        return False
    normalized_headers = {_normalize_header(header) for header in table[0]}
    return {"模型", "输入价格", "输出价格", "缓存读取", "缓存写入"}.issubset(normalized_headers)


def _models_from_table(table: list[dict[str, str]], document: RawDocument) -> list[ModelPricing]:
    models: list[ModelPricing] = []
    for row in table:
        cells = {_normalize_header(header): value for header, value in row.items()}
        model_name = _clean_model_name(cells.get("模型", ""))
        if not model_name:
            continue

        prices = PriceSet(
            input=_flat_price(cells.get("输入价格", ""), document, "Input"),
            output=_flat_price(cells.get("输出价格", ""), document, "Output"),
            cache_read=_flat_price(cells.get("缓存读取", ""), document, "Cache Read"),
            cache_write=_flat_price(cells.get("缓存写入", ""), document, "Cache Write"),
            cache_write_long=None,
            implicit_cache_read=None,
        )
        models.append(
            ModelPricing(
                id=normalize_model_id(model_name),
                name=model_name,
                aliases=[],
                currency="CNY",
                prices=prices,
                metadata={
                    "source_model_name": model_name,
                    "source_columns": row,
                },
            )
        )
    return models


def _normalize_header(value: str) -> str:
    return value.replace("**", "").split("<br", 1)[0].strip()


def _clean_model_name(value: str) -> str:
    return value.replace("**", "").replace("`", "").strip()


def _flat_price(value: str, document: RawDocument, label: str) -> FlatPrice | None:
    stripped = value.strip()
    if not stripped or stripped in {"-", "—", "——", "N/A"}:
        return None
    price = parse_amount(stripped)
    return FlatPrice(
        price=price,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {price} 元 / 1M tokens",
    )
