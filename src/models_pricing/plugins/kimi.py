from __future__ import annotations

import ast
import re
from datetime import datetime

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, normalize_price_per_1m_tokens, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PricingSource, ProviderPricing

# Kimi consolidated its per-model pricing pages into a single aggregate page.
# The former chat-k3/chat-k27-code/chat-k26 URLs now serve that same aggregate
# content, and chat-k25/chat-v1 serve the model list page, which carries no
# pricing table at all.
PRICING_URLS = [
    "https://platform.kimi.com/docs/pricing/chat.md",
]


class Plugin:
    provider_id = "kimi"
    provider_name = "Kimi"
    homepage = "https://platform.kimi.com"
    sources = [
        PricingSource(url=url, description="Kimi model pricing documentation")
        for url in PRICING_URLS
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [
            context.fetch.get_text(url, cache_key=f"kimi-{url.rsplit('/', 1)[-1].removesuffix('.md')}")
            for url in PRICING_URLS
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        models: list[ModelPricing] = []
        for document in documents:
            models.extend(_models_from_document(document))

        return ProviderPricing(
            id=self.provider_id,
            name=self.provider_name,
            homepage=self.homepage,
            sources=[
                PricingSource(
                    url=source.url,
                    description=source.description,
                    retrieved_at=_retrieved_at_for_source(source.url, documents),
                )
                for source in self.sources
            ],
            models=models,
        )


def _retrieved_at_for_source(url: str, documents: list[RawDocument]) -> datetime | None:
    for document in documents:
        if document.url == url:
            return document.retrieved_at
    return documents[0].retrieved_at if documents else None


def _models_from_document(document: RawDocument) -> list[ModelPricing]:
    headers, rows = _doc_table(document.content)
    models: list[ModelPricing] = []
    for row in rows:
        cells = dict(zip(headers, row, strict=True))
        model_name = _clean_cell(cells.get("模型", ""))
        if not model_name:
            continue

        unit = _clean_cell(cells.get("计费单位", ""))
        context_window = _parse_token_count(cells.get("上下文窗口", ""))
        input_cell = cells.get("输入价格（缓存未命中）", cells.get("输入价格", ""))
        cache_read_cell = cells.get("输入价格（缓存命中）", "")
        output_cell = cells.get("输出价格", "")

        metadata: dict[str, object] = {
            "source_model_name": model_name,
            "source_columns": cells,
        }
        if context_window is not None:
            metadata["context_window_tokens"] = context_window

        models.append(
            ModelPricing(
                id=normalize_model_id(model_name),
                name=model_name,
                aliases=[],
                currency="CNY",
                prices=PriceSet(
                    input=_flat_price(input_cell, document, "Input", unit),
                    output=_flat_price(output_cell, document, "Output", unit),
                    cache_read=_flat_price(cache_read_cell, document, "Cache Read", unit),
                    cache_write=None,
                    cache_write_long=None,
                    implicit_cache_read=None,
                ),
                metadata=metadata,
            )
        )
    return models


def _doc_table(content: str) -> tuple[list[str], list[list[str]]]:
    columns_match = re.search(r"columns=\{\s*\[(?P<columns>.*?)\]\s*\}", content, flags=re.S)
    rows_match = re.search(r"rows=\{\s*\[(?P<rows>.*?)\]\s*\}", content, flags=re.S)
    if columns_match is None or rows_match is None:
        raise ValueError("expected Kimi DocTable columns and rows")

    headers = _parse_columns(columns_match.group("columns"))
    rows = ast.literal_eval(f"[{rows_match.group('rows')}]")
    return headers, rows


def _parse_columns(value: str) -> list[str]:
    return re.findall(r'title:\s*"([^"]+)"', value)


def _clean_cell(value: str) -> str:
    return value.replace("`", "").strip()


def _parse_token_count(value: str) -> int | None:
    cleaned = _clean_cell(value)
    if not cleaned:
        return None
    match = re.search(r"\d[\d,]*", cleaned)
    if not match:
        return None
    return int(match.group(0).replace(",", ""))


def _flat_price(value: str, document: RawDocument, label: str, unit: str) -> FlatPrice | None:
    stripped = _clean_cell(value)
    if not stripped or stripped in {"-", "—", "——", "N/A"}:
        return None
    price = normalize_price_per_1m_tokens(parse_amount(stripped), unit)
    return FlatPrice(
        price=price,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {price} CNY / 1M tokens",
    )
