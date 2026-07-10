from __future__ import annotations

import re
import ast
from decimal import Decimal

from bs4 import BeautifulSoup

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, normalize_price_per_1m_tokens, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PriceTier, PricingSource, ProviderPricing, TieredPrice
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://developers.openai.com/api/docs/pricing.md"


class Plugin:
    provider_id = "openai"
    provider_name = "OpenAI"
    homepage = "https://openai.com"
    sources = [
        PricingSource(url=PRICING_URL, description="OpenAI API pricing page"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(PRICING_URL, cache_key="openai-pricing")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        models: dict[str, ModelPricing] = {}
        for model in _parse_mdx_rows(document):
            models[model.id] = model
        for table in extract_html_or_markdown_tables(document.content):
            for row in table:
                normalized_row = {_normalize_header(key): value for key, value in row.items()}
                model_name = normalized_row.get("model", "").strip()
                if not model_name or not _looks_like_token_pricing(normalized_row):
                    continue

                model_id = normalize_model_id(model_name)
                prices = PriceSet(
                    input=_price(normalized_row.get("input"), document, "Input"),
                    output=_price(normalized_row.get("output"), document, "Output"),
                    cache_read=_price(
                        normalized_row.get("cached input") or normalized_row.get("cached inputs"),
                        document,
                        "Cached Input",
                    ),
                    cache_write=None,
                    cache_write_long=None,
                    implicit_cache_read=None,
                )
                if prices.input is None and prices.output is None and prices.cache_read is None:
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
        for model in _parse_heading_sections(document):
            models.setdefault(model.id, model)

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


def _parse_mdx_rows(document: RawDocument) -> list[ModelPricing]:
    models: list[ModelPricing] = []
    match = re.search(r"<TextTokenPricingTables\b.*?rows=\{\[(?P<rows>.*?)\]\}", document.content, flags=re.S)
    if not match:
        return models

    rows_literal = "[" + match.group("rows").strip() + "]"
    try:
        rows = ast.literal_eval(rows_literal.replace("null", "None"))
    except (SyntaxError, ValueError):
        return models

    for row in rows:
        if not isinstance(row, list) or len(row) < 4:
            continue
        source_model_name = str(row[0])
        model_name, max_input_tokens = _clean_mdx_model_name(source_model_name)
        has_cache_write_column = len(row) >= 5
        if has_cache_write_column and max_input_tokens is None:
            max_input_tokens = 271_999
        cache_write_value = row[3] if has_cache_write_column else None
        output_value = row[4] if has_cache_write_column else row[3]
        input_price = _mdx_price(row[1], document, "Input", max_input_tokens, long_context_multiplier=Decimal("2"))
        cache_read = _mdx_price(row[2], document, "Cached input", max_input_tokens, long_context_multiplier=Decimal("2"))
        cache_write = _mdx_price(
            cache_write_value,
            document,
            "Cache writes",
            max_input_tokens,
            long_context_multiplier=Decimal("2"),
        )
        output_price = _mdx_price(output_value, document, "Output", max_input_tokens, long_context_multiplier=Decimal("1.5"))
        if input_price is None and output_price is None and cache_read is None and cache_write is None:
            continue
        models.append(
            ModelPricing(
                id=normalize_model_id(model_name),
                name=model_name,
                aliases=[],
                currency="USD",
                prices=PriceSet(
                    input=input_price,
                    output=output_price,
                    cache_read=cache_read,
                    cache_write=cache_write,
                    cache_write_long=None,
                    implicit_cache_read=None,
                ),
                metadata={
                    "source_model_name": source_model_name,
                    "source_format": "mdx_rows",
                    **({"max_input_tokens": max_input_tokens} if max_input_tokens is not None else {}),
                },
            )
        )
    return models


def _clean_mdx_model_name(value: str) -> tuple[str, int | None]:
    match = re.search(r"\s*\(<\s*(?P<limit>\d+)\s*K\s+context\s+length\)", value, flags=re.I)
    if not match:
        return value.strip(), None
    max_input_tokens = int(match.group("limit")) * 1000 - 1
    model_name = value[: match.start()] + value[match.end() :]
    return model_name.strip(), max_input_tokens


def _mdx_price(
    value: object,
    document: RawDocument,
    label: str,
    max_input_tokens: int | None = None,
    long_context_multiplier: Decimal = Decimal("1"),
) -> FlatPrice | TieredPrice | None:
    if value in (None, "", "-"):
        return None
    amount = Decimal(str(value))
    if max_input_tokens is not None:
        return TieredPrice(
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=(
                f"{label}: ${amount} / 1M tokens for input context <{max_input_tokens + 1}; "
                f"{long_context_multiplier}x long-context rate for input context >={max_input_tokens + 1}"
            ),
            tiers=[
                PriceTier(
                    min_input_tokens=0,
                    max_input_tokens=max_input_tokens,
                    price=amount,
                ),
                PriceTier(
                    min_input_tokens=max_input_tokens + 1,
                    max_input_tokens=None,
                    price=amount * long_context_multiplier,
                ),
            ],
        )
    return FlatPrice(
        price=amount,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: ${amount} / 1M tokens",
    )


def _normalize_header(value: str) -> str:
    return " ".join(value.lower().replace("\xa0", " ").split())


def _looks_like_token_pricing(row: dict[str, str]) -> bool:
    keys = set(row)
    return "model" in keys and bool(keys & {"input", "output", "cached input", "cached inputs"})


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
    if amount == Decimal("0") and "free" in stripped.lower():
        return None
    return FlatPrice(
        price=amount,
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {stripped}",
    )


def _parse_heading_sections(document: RawDocument) -> list[ModelPricing]:
    text_content = BeautifulSoup(document.content, "html.parser").get_text("\n")
    sections = re.split(r"(?m)^(?=(?:##\s+)?(?:GPT|gpt|o1|o3|o4|text-|codex))", text_content)
    models: list[ModelPricing] = []
    for section in sections:
        lines = [line.strip() for line in section.splitlines() if line.strip()]
        if not lines:
            continue
        model_name = lines[0].strip("# ")
        if not _looks_like_model_name(model_name):
            continue
        text = "\n".join(lines[1:20])
        input_price = _labeled_price(text, "Input", document)
        output_price = _labeled_price(text, "Output", document)
        cached_price = _labeled_price(text, "Cached input", document)
        if input_price is None and output_price is None and cached_price is None:
            input_price = _inline_price(text, "input", document)
            output_price = _inline_price(text, "output", document)
            cached_price = _inline_price(text, "cached input", document)
        if input_price is None and output_price is None and cached_price is None:
            continue
        models.append(
            ModelPricing(
                id=normalize_model_id(model_name),
                name=model_name,
                aliases=[],
                currency="USD",
                prices=PriceSet(
                    input=input_price,
                    output=output_price,
                    cache_read=cached_price,
                    cache_write=None,
                    cache_write_long=None,
                    implicit_cache_read=None,
                ),
                metadata={"source_model_name": model_name},
            )
        )
    return models


def _looks_like_model_name(value: str) -> bool:
    lowered = value.lower()
    return lowered.startswith(("gpt", "o1", "o3", "o4", "text-", "codex"))


def _labeled_price(text: str, label: str, document: RawDocument) -> FlatPrice | None:
    pattern = rf"{re.escape(label)}:\s*\n?\s*(\$[0-9][0-9.,]*\s*/\s*1M\s+tokens)"
    match = re.search(pattern, text, flags=re.I)
    if not match:
        return None
    return _price(match.group(1), document, label)


def _inline_price(text: str, label: str, document: RawDocument) -> FlatPrice | None:
    pattern = rf"(\$[0-9][0-9.,]*\s*/\s*1M\s+{re.escape(label)}\s+tokens)"
    match = re.search(pattern, text, flags=re.I)
    if not match:
        return None
    return _price(match.group(1), document, label.title())
