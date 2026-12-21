from __future__ import annotations

import json
import re
from decimal import Decimal

from bs4 import BeautifulSoup

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, optional_token_count, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelLimits,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    TieredPrice,
)

PRICING_URL = "https://siliconflow.cn/pricing"

_CHAT_SECTION = "对话模型"

# Chat price columns, in the order they appear within each tier triple.
_PRICE_ROLES = ("input", "output", "cache_read")

# The page streams its model catalog to the client as React Server Components
# string chunks; the catalog JSON only exists once the chunks are concatenated.
_FLIGHT_CHUNK_PATTERN = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_MODELS_KEY = '"models":'

# The page styles its tables with CSS modules, so class names read
# `PricingSection_<name>__<hash>`; the hash changes between builds.
_CSS_MODULE_PREFIX = "PricingSection_"


class Plugin:
    provider_id = "siliconflow"
    provider_name = "SiliconFlow"
    homepage = "https://siliconflow.cn"
    models_dev_providers: tuple[str, ...] = ("siliconflow-cn",)
    sources = [
        PricingSource(url=PRICING_URL, description="SiliconFlow model pricing page（对话模型 & 价格）"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(PRICING_URL, cache_key="siliconflow-pricing")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        soup = BeautifulSoup(document.content, "html.parser")
        section = soup.find("h2", string=lambda text: text and _CHAT_SECTION in text)
        if section is None:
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
                models=[],
            )

        container = section.find_next_sibling("div", class_=_css_module("table"))
        if container is None:
            raise ValueError("expected SiliconFlow chat pricing table after its heading")
        rows = container.find_all("div", class_=_css_module("row"))
        context_tokens = _context_tokens(document.content)
        models = [
            model
            for model in (_model_from_row(row, document, context_tokens) for row in rows)
            if model is not None
        ]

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


def _context_tokens(content: str) -> dict[str, int | None]:
    flight = "".join(json.loads(chunk) for chunk in _FLIGHT_CHUNK_PATTERN.findall(content))
    start = flight.find(_MODELS_KEY + "[")
    if start == -1:
        raise ValueError("expected SiliconFlow model catalog in page payload")
    catalog, _ = json.JSONDecoder().raw_decode(flight, start + len(_MODELS_KEY))
    # contextLen is 0 for models whose context window the site does not list.
    return {
        normalize_model_id(entry["modelName"]): optional_token_count(entry["contextLen"])
        for entry in catalog
    }


def _model_from_row(row, document: RawDocument, context_tokens: dict[str, int | None]) -> ModelPricing | None:
    cells = row.find_all("div", recursive=False)
    link = cells[0].find("a")
    model_name = _model_name(link)
    full_id = link.get("title") or model_name

    # Price cells are laid out in consecutive triples (input, output,
    # cache_read) per tier.
    price_cells = cells[1:]
    chunks = [price_cells[i : i + 3] for i in range(0, len(price_cells), 3)]
    parsed_chunks: list[tuple[str, list[Decimal | None]]] = []
    for chunk in chunks:
        condition = _condition(chunk[0])
        parsed_chunks.append((condition, [_price(cell) for cell in chunk[:3]]))

    # Time-of-day (peak/off-peak) pricing cannot be represented as token-count
    # tiers, so skip such models entirely.
    if any(_is_time_based(condition) for condition, _ in parsed_chunks):
        return None

    tiers = _parse_tiers(parsed_chunks)
    model_id = normalize_model_id(full_id)
    return ModelPricing(
        id=model_id,
        name=full_id,
        aliases=[],
        currency="CNY",
        prices=PriceSet(
            input=_price_from_tiers(tiers["input"], document, "Input"),
            output=_price_from_tiers(tiers["output"], document, "Output"),
            cache_read=_price_from_tiers(tiers["cache_read"], document, "Input (Cache Hit)"),
            cache_write=None,
            cache_write_long=None,
            implicit_cache_read=None,
        ),
        limits=ModelLimits(context_tokens=context_tokens.get(model_id)),
        metadata={
            "source_model_name": model_name,
            "source_full_id": full_id,
        },
    )


def _css_module(*names: str):
    prefixes = tuple(f"{_CSS_MODULE_PREFIX}{name}__" for name in names)
    return lambda cls: cls is not None and cls.startswith(prefixes)


def _model_name(link) -> str:
    return link.get_text(strip=True)


def _condition(cell) -> str:
    span = cell.find("span", class_=_css_module("labels"))
    return span.get_text(strip=True) if span else ""


def _price(cell) -> Decimal | None:
    span = cell.find("span", class_=_css_module("priceValue", "freePrice", "missingPrice"))
    value = span.get_text(strip=True) if span else ""
    if value in {"", "-"}:
        return None
    if value == "免费":
        return Decimal("0")
    return parse_amount(value)


def _is_time_based(condition: str) -> bool:
    return any(marker in condition for marker in ("费用", "时段", "～"))


def _parse_tiers(chunks: list[tuple[str, list[Decimal | None]]]) -> dict[str, list[PriceTier]]:
    # A single chunk with no condition is a flat price (unbounded). Otherwise
    # each chunk is one token-range tier; chunks without a token range that
    # appear alongside other tiers are ambiguous and are dropped.
    result: dict[str, list[PriceTier]] = {"input": [], "output": [], "cache_read": []}
    for condition, prices in chunks:
        if condition:
            lower, upper = _tier_bounds(condition)
        elif len(chunks) == 1:
            lower, upper = 0, None
        else:
            continue
        for role, price in zip(_PRICE_ROLES, prices, strict=False):
            if price is not None:
                result[role].append(
                    PriceTier(
                        min_input_tokens=lower,
                        max_input_tokens=upper,
                        min_output_tokens=None,
                        max_output_tokens=None,
                        price=price,
                    )
                )
    for role in result:
        result[role].sort(key=_tier_lower_bound)
    return result


def _tier_lower_bound(tier: PriceTier) -> int:
    return tier.min_input_tokens or 0


def _tier_bounds(condition: str) -> tuple[int | None, int | None]:
    match = re.search(r"\[\s*(\d+)k?\s*,\s*([^)\s]+)", condition)
    if not match:
        return 0, None
    lower = int(match.group(1)) * 1000
    upper_text = match.group(2)
    if upper_text in {"+", "+∞", "∞"}:
        return lower, None
    upper_k = re.sub(r"k$", "", upper_text, flags=re.I)
    return lower, int(upper_k) * 1000 - 1


def _price_from_tiers(tiers: list[PriceTier], document: RawDocument, label: str) -> FlatPrice | TieredPrice | None:
    if not tiers:
        return None
    if len(tiers) == 1 and _is_unbounded_input_tier(tiers[0]):
        return FlatPrice(
            price=tiers[0].price,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {tiers[0].price} 元 / 1M tokens",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: SiliconFlow conditional pricing table",
        basis="input_tokens",
        tiers=tiers,
    )


def _is_unbounded_input_tier(tier: PriceTier) -> bool:
    return (
        tier.min_input_tokens == 0
        and tier.max_input_tokens is None
        and tier.min_output_tokens is None
        and tier.max_output_tokens is None
    )