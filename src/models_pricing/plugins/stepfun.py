from __future__ import annotations

import re
from decimal import Decimal

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, parse_amount, parse_reasoning_efforts
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    ReasoningEffort,
    TieredPrice,
)
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://platform.stepfun.com/docs/zh/guides/pricing/details.md"
REASONING_URL = "https://platform.stepfun.com/docs/zh/guides/developer/reasoning.md"

# The reasoning guide states effort levels in one paragraph of clauses such as
# "Step 5 Preview 与 Step 3.7 Flash 支持 `low`、`medium`、`high`".
_EFFORT_PARAGRAPH_MARKER = "控制思考深度"
_CLAUSE_SEPARATOR = re.compile(r"[；。]")
_EFFORT_CLAUSE = re.compile(r"(?P<names>[A-Za-z0-9. ]+?(?: 与 [A-Za-z0-9. ]+?)*) 支持 (?P<list>`[a-z]+`(?:、`[a-z]+`)*)")


class Plugin:
    provider_id = "stepfun"
    provider_name = "StepFun"
    homepage = "https://platform.stepfun.com"
    models_dev_providers: tuple[str, ...] = ("stepfun",)
    sources = [
        PricingSource(url=PRICING_URL, description="StepFun pricing and rate limits documentation"),
        PricingSource(url=REASONING_URL, description="StepFun reasoning model guide"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [
            context.fetch.get_text(PRICING_URL, cache_key="stepfun-pricing-details"),
            context.fetch.get_text(REASONING_URL, cache_key="stepfun-reasoning"),
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = next(document for document in documents if document.url == PRICING_URL)
        tables = [_normalize_headers(table) for table in extract_html_or_markdown_tables(document.content)]
        models: list[ModelPricing] = []
        for table in tables:
            if not _is_token_pricing_table(table):
                continue
            models.extend(_models_from_table(table, document))

        reasoning = next((document for document in documents if document.url == REASONING_URL), None)
        if reasoning is not None:
            efforts = _reasoning_efforts(reasoning)
            models = [
                model.model_copy(update={"reasoning_efforts": efforts[model.id]}) if model.id in efforts else model
                for model in models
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


def _reasoning_efforts(document: RawDocument) -> dict[str, list[ReasoningEffort]]:
    paragraph = next((line for line in document.content.splitlines() if _EFFORT_PARAGRAPH_MARKER in line), None)
    if paragraph is None:
        raise ValueError("StepFun reasoning guide has no effort paragraph")
    efforts: dict[str, list[ReasoningEffort]] = {}
    for clause in _CLAUSE_SEPARATOR.split(paragraph):
        match = _EFFORT_CLAUSE.fullmatch(clause.strip())
        if match is None:
            continue
        levels = parse_reasoning_efforts(level.strip("`") for level in match.group("list").split("、"))
        for name in match.group("names").split(" 与 "):
            efforts[normalize_model_id(name)] = levels
    if not efforts:
        raise ValueError("StepFun effort paragraph names no model levels")
    return efforts


class _ParsedRow:
    def __init__(
        self,
        *,
        model_name: str,
        input_price: Decimal,
        cache_read_price: Decimal,
        output_price: Decimal,
        tiers: tuple[int | None, int | None, int | None, int | None],
        source_row: dict[str, str],
    ) -> None:
        self.model_name = model_name
        self.input_price = input_price
        self.cache_read_price = cache_read_price
        self.output_price = output_price
        self.tiers = tiers
        self.source_row = source_row


_HEADER_PUNCTUATION = str.maketrans({"（": "(", "）": ")"})


_MODEL_COLUMNS = ("模型", "Model ID")


def _normalize_header(value: str) -> str:
    return " ".join(value.translate(_HEADER_PUNCTUATION).split())


def _normalize_headers(table: list[dict[str, str]]) -> list[dict[str, str]]:
    # Upstream mixes full-width and half-width parentheses in otherwise identical
    # column titles, so normalize before matching headers.
    return [{_normalize_header(key): value for key, value in row.items()} for row in table]


def _is_token_pricing_table(table: list[dict[str, str]]) -> bool:
    if not table:
        return False
    headers = set(table[0])
    if not headers & set(_MODEL_COLUMNS):
        return False
    return {
        "输入价格(缓存未命中)",
        "输入价格(缓存命中)",
        "输出价格",
    }.issubset(headers)


def _model_cell(row: dict[str, str]) -> str:
    for column in _MODEL_COLUMNS:
        if column in row:
            return row[column]
    return ""


def _models_from_table(table: list[dict[str, str]], document: RawDocument) -> list[ModelPricing]:
    grouped: dict[str, list[_ParsedRow]] = {}
    for row in table:
        model_name = _model_name(_model_cell(row))
        if not model_name:
            continue
        prices = (
            _token_price(row["输入价格(缓存未命中)"]),
            _token_price(row["输入价格(缓存命中)"]),
            _token_price(row["输出价格"]),
        )
        if any(price is None for price in prices):
            continue
        grouped.setdefault(model_name, []).append(
            _ParsedRow(
                model_name=model_name,
                input_price=prices[0],
                cache_read_price=prices[1],
                output_price=prices[2],
                tiers=_condition_tiers(row.get("条件", "")),
                source_row=row,
            )
        )

    return [_model_from_rows(model_name, rows, document) for model_name, rows in grouped.items()]


def _model_name(value: str) -> str:
    name = re.sub(r"[（(]\s*推荐\s*[）)]", "", value).strip()
    return name.strip("`").strip()


def _token_price(value: str) -> Decimal | None:
    normalized = value.strip()
    if not normalized or normalized in {"-", "—", "——", "N/A", "限免中", "限时免费", "免费"}:
        return None
    return parse_amount(normalized)


def _condition_tiers(value: str) -> tuple[int | None, int | None, int | None, int | None]:
    normalized = value.strip().replace("\\<", "<")
    if not normalized or normalized == "-":
        return (0, None, None, None)
    input_min, input_max = _bound(normalized, "输入")
    output_min, output_max = _bound(normalized, "输出")
    return (input_min, input_max, output_min, output_max)


def _bound(value: str, label: str) -> tuple[int | None, int | None]:
    match = re.search(rf"(\d+)k\s*<\s*{re.escape(label)}\s*≤\s*(\d+)k", value, flags=re.I)
    if match:
        return _k_tokens(match.group(1)) + 1, _k_tokens(match.group(2))
    match = re.search(rf"{re.escape(label)}\s*≤\s*(\d+)k", value, flags=re.I)
    if match:
        return 0, _k_tokens(match.group(1))
    match = re.search(rf"{re.escape(label)}\s*>\s*(\d+)k", value, flags=re.I)
    if match:
        return _k_tokens(match.group(1)) + 1, None
    return None, None


def _k_tokens(value: str) -> int:
    return int(value) * 1000


def _model_from_rows(model_name: str, rows: list[_ParsedRow], document: RawDocument) -> ModelPricing:
    input_tiers = [
        _price_tier(row.tiers, row.input_price)
        for row in rows
    ]
    cache_read_tiers = [
        _price_tier(row.tiers, row.cache_read_price)
        for row in rows
    ]
    output_tiers = [
        _price_tier(row.tiers, row.output_price)
        for row in rows
    ]
    return ModelPricing(
        id=normalize_model_id(model_name),
        name=model_name,
        aliases=[],
        currency="CNY",
        prices=PriceSet(
            input=_price_from_tiers(input_tiers, document, "Input (Cache Miss)"),
            output=_price_from_tiers(output_tiers, document, "Output"),
            cache_read=_price_from_tiers(cache_read_tiers, document, "Input (Cache Hit)"),
            cache_write=None,
            cache_write_long=None,
            implicit_cache_read=None,
        ),
        metadata={
            "source_model_name": model_name,
            "source_rows": [row.source_row for row in rows],
        },
    )


def _price_tier(
    bounds: tuple[int | None, int | None, int | None, int | None],
    price: Decimal,
) -> PriceTier:
    input_min, input_max, output_min, output_max = bounds
    return PriceTier(
        min_input_tokens=input_min,
        max_input_tokens=input_max,
        min_output_tokens=output_min,
        max_output_tokens=output_max,
        price=price,
    )


def _price_from_tiers(tiers: list[PriceTier], document: RawDocument, label: str) -> FlatPrice | TieredPrice:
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
        source_text=f"{label}: StepFun conditional pricing table",
        basis=_tier_basis(tiers),
        tiers=tiers,
    )


def _is_unbounded_input_tier(tier: PriceTier) -> bool:
    return (
        tier.min_input_tokens == 0
        and tier.max_input_tokens is None
        and tier.min_output_tokens is None
        and tier.max_output_tokens is None
    )


def _tier_basis(tiers: list[PriceTier]) -> str:
    has_input = any(tier.min_input_tokens is not None for tier in tiers)
    has_output = any(tier.min_output_tokens is not None for tier in tiers)
    if has_input and has_output:
        return "input_output_tokens"
    if has_output:
        return "output_tokens"
    return "input_tokens"
