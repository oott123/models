from __future__ import annotations

import re
from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, normalize_price_per_1m_tokens, parse_amount
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    TieredPrice,
)

PRICING_PAGE_URL = "https://bigmodel.cn/pricing"
APP_SCRIPT_PATTERN = re.compile(r'src="(?P<src>[^"]*/js/app\.[^"]+\.js)"')


class Plugin:
    provider_id = "zhipu"
    provider_name = "Zhipu AI"
    homepage = "https://bigmodel.cn"
    sources = [
        PricingSource(url=PRICING_PAGE_URL, description="Zhipu AI pricing page app bundle"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        page = context.fetch.get_text(PRICING_PAGE_URL, cache_key="zhipu-pricing-page")
        app = context.fetch.get_text(_app_script_url(page.content), cache_key="zhipu-pricing-app")
        return [app]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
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
            models=_parse_flagship_models(document),
        )


def _app_script_url(content: str) -> str:
    match = APP_SCRIPT_PATTERN.search(content)
    if not match:
        return "https://bigmodel.cn/js/app.js"
    src = match.group("src")
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("http"):
        return src
    return "https://bigmodel.cn" + src


def _parse_flagship_models(document: RawDocument) -> list[ModelPricing]:
    block_match = re.search(r"newModel:\{.*?model:\[(?P<sections>.*?)\]\}\}", document.content, flags=re.S)
    if not block_match:
        return []

    models: list[ModelPricing] = []
    for section in re.finditer(
        # modelList is followed by the section's closing "}" and then either
        # ",{modelName:" (another section) or the end of the block's model
        # array (whose closing "]" is consumed by the outer block pattern), so
        # the lookahead must accept both shapes. Value arrays inside a row are
        # never followed by "}", so only the modelList closer can be "}$" or
        # "},{modelName:".
        r'modelName:"(?P<category>[^"]+)".*?modelList:\[(?P<rows>.*?)\](?=},{modelName:|\}$)',
        block_match.group("sections"),
        flags=re.S,
    ):
        category = section.group("category")
        grouped = _group_rows_by_model(_parse_flagship_rows(section.group("rows")))
        for name, rows in grouped.items():
            input_price = _price(rows, "inPrice", document, "Input")
            output_price = _price(rows, "outPrice", document, "Output")
            cache_read = _price(rows, "hit", document, "Cache Hit")
            cache_write = _flat_price(str(rows[0].get("storage", "")), document, "Cache Storage")
            if input_price is None and output_price is None and cache_read is None:
                continue

            models.append(
                ModelPricing(
                    id=normalize_model_id(name),
                    name=name,
                    aliases=[],
                    currency="CNY",
                    prices=PriceSet(
                        input=input_price,
                        output=output_price,
                        cache_read=cache_read,
                        cache_write=cache_write,
                        cache_write_long=None,
                        implicit_cache_read=None,
                    ),
                    metadata={
                        "source_model_name": name,
                        "category": category,
                        "source_format": "pricing_page_app_bundle",
                        "source_rows": rows,
                    },
                )
            )
    return models


def _group_rows_by_model(rows: list[dict[str, object]]) -> dict[str, list[dict[str, object]]]:
    current_name = ""
    grouped: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        name = row.get("name")
        if isinstance(name, str) and name:
            current_name = name
        if current_name:
            grouped.setdefault(current_name, []).append(row)
    return grouped


def _parse_flagship_rows(content: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for row_match in re.finditer(r"\{(?P<row>.*?)(?=\},\{|\}$)", content, flags=re.S):
        row_text = row_match.group("row")
        row: dict[str, object] = {"name": _string_field(row_text, "name")}
        for key in ("upDownText", "inPrice", "outPrice", "hit"):
            row[key] = _array_field(row_text, key)
        for key in ("storage", "decode", "input_model1", "input_model2", "intro"):
            value = _string_field(row_text, key)
            if value:
                row[key] = value
        rows.append(row)
    return rows


def _price(
    rows: list[dict[str, object]],
    price_key: str,
    document: RawDocument,
    label: str,
) -> TieredPrice | FlatPrice | None:
    tiers: list[PriceTier] = []
    for index, row in enumerate(rows):
        values = row.get(price_key)
        # Price cells may carry two values (e.g. ["0.4元","0.8元"] under a
        # "5折限时两周" badge): the first is the promotional price, the last
        # the list price, which the page renders struck-through. Report the
        # list price.
        price_text = values[-1] if isinstance(values, list) and values else None
        if not isinstance(price_text, str) or not _is_supported_token_price(price_text):
            continue
        input_min, input_max = _token_bounds(row.get("upDownText"), "输入")
        output_min, output_max = _token_bounds(row.get("upDownText"), "输出")
        if (input_min, input_max, output_min, output_max) == (None, None, None, None):
            # Rows whose upDownText carries no 输入/输出 range (e.g. GLM-5.2's
            # context-window marker) are flat prices; mark them as an
            # unbounded input tier so single-tier models collapse to FlatPrice.
            input_min = 0
        tiers.append(
            PriceTier(
                min_input_tokens=input_min,
                max_input_tokens=input_max,
                min_output_tokens=output_min,
                max_output_tokens=output_max,
                price=_normalized_amount(price_text),
            )
        )

    if not tiers:
        return None
    basis = _tier_basis(tiers)
    if len(tiers) == 1 and _is_unbounded_input_tier(tiers[0]):
        return FlatPrice(
            price=tiers[0].price,
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {tiers[0].price} 元 / 百万tokens",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: flagship tiered pricing table",
        basis=basis,
        tiers=tiers,
    )


def _tier_basis(tiers: list[PriceTier]) -> str:
    has_input = any(tier.min_input_tokens is not None for tier in tiers)
    has_output = any(tier.min_output_tokens is not None for tier in tiers)
    if has_input and has_output:
        return "input_output_tokens"
    if has_output:
        return "output_tokens"
    return "input_tokens"


def _is_unbounded_input_tier(tier: PriceTier) -> bool:
    return (
        tier.min_input_tokens == 0
        and tier.max_input_tokens is None
        and tier.min_output_tokens is None
        and tier.max_output_tokens is None
    )


def _flat_price(value: str, document: RawDocument, label: str) -> FlatPrice | None:
    stripped = value.strip()
    if not _is_supported_token_price(stripped):
        return None
    return FlatPrice(
        price=_normalized_amount(stripped),
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: {stripped}",
    )


def _token_bounds(value: object, label: str) -> tuple[int | None, int | None]:
    texts = value if isinstance(value, list) else []
    for text in texts:
        if not isinstance(text, str):
            continue
        match = re.search(
            rf"{re.escape(label)}长度\s*\[\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\)",
            text,
        )
        if match:
            return _k_tokens_to_tokens(match.group(1)), _k_tokens_to_tokens(match.group(2)) - 1
        match = re.search(rf"{re.escape(label)}长度\s*\[\s*(\d+(?:\.\d+)?)\s*\+\s*\)", text)
        if match:
            return _k_tokens_to_tokens(match.group(1)), None
        if label == "输入":
            match = re.fullmatch(r"(\d+(?:\.\d+)?)K", text.strip(), flags=re.I)
            if match:
                return 0, _k_tokens_to_tokens(match.group(1)) - 1
    return None, None


def _string_field(content: str, key: str) -> str:
    match = re.search(rf'{re.escape(key)}:"(?P<value>[^"]*)"', content)
    return match.group("value") if match else ""


def _array_field(content: str, key: str) -> list[str]:
    match = re.search(rf'{re.escape(key)}:\[(?P<values>[^\]]*)\]', content)
    if not match:
        return []
    return re.findall(r'"([^"]*)"', match.group("values"))


def _is_supported_token_price(value: str) -> bool:
    normalized = value.lower().replace(" ", "")
    if normalized in {"", "free", "免费", "notsupported", "不支持", "限时免费"}:
        return False
    return "token" in normalized or "元" in normalized


def _normalized_amount(value: str) -> Decimal:
    normalized = value.replace("元", "CNY").replace("¥", "CNY")
    normalized = normalized.replace("百万", "1M").replace("千", "1K")
    return normalize_price_per_1m_tokens(parse_amount(normalized), normalized)


def _k_tokens_to_tokens(value: str) -> int:
    return int(Decimal(value) * Decimal("1000"))
