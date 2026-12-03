from __future__ import annotations

import re

from bs4 import BeautifulSoup

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import normalize_model_id, parse_amount, parse_reasoning_efforts, parse_token_count
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    Modality,
    ModelLimits,
    ModelPricing,
    PriceSet,
    PricingSource,
    ProviderPricing,
    ReasoningEffort,
)

PRICING_URL = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing"
THINKING_URL = "https://api-docs.deepseek.com/zh-cn/guides/thinking_mode"

_PRICE_ROW_LABELS = (
    ("百万tokens输入（缓存命中）", "cache_read", "Cached Input"),
    ("百万tokens输入（缓存未命中）", "input", "Input"),
    ("百万tokens输出", "output", "Output"),
)

_PRICE_KIND_LABELS = {kind: label for _text, kind, label in _PRICE_ROW_LABELS}

# Time-of-day bands. The page prices every model twice: 高峰时段 (peak, the
# nominal list price) and 空闲时段 (off-peak, exactly half of peak). The export
# schema has no time dimension, so peak is recorded and off-peak rows are
# ignored.
_PEAK_BAND_LABEL = "高峰时段"
_OFF_PEAK_BAND_LABEL = "空闲时段"

_DETAIL_ROW_LABELS = {
    "模型版本": "model_version",
    "上下文长度": "context_length",
    "输出长度": "max_output_length",
    "图像理解": "image_understanding",
}
_MAX_OUTPUT_PREFIX = "最大"
_IMAGE_SUPPORT: dict[str, list[Modality]] = {"支持": ["text", "image"], "不支持": ["text"]}

_MODEL_FOOTNOTE_PATTERN = re.compile(r"\s*\(\d+\)\s*$")

# The thinking-mode guide applies to every model. Its control table gives the
# effort levels in the "思考强度控制" row, OpenAI-format column; accepted
# aliases (minimal -> low, ...) are listed separately and are not levels.
_EFFORT_ROW_LABEL = "思考强度控制"
_OPENAI_FORMAT_COLUMN = "控制参数（OpenAI 格式）"
_EFFORT_PARAMETER = re.compile(r'\{"reasoning_effort": "(?P<list>[a-z]+(?:/[a-z]+)*)"\}')
_DEFAULT_EFFORT = re.compile(r"effort 默认为 (?P<level>[a-z]+)")


class Plugin:
    provider_id = "deepseek"
    provider_name = "DeepSeek"
    homepage = "https://www.deepseek.com"
    models_dev_providers: tuple[str, ...] = ("deepseek",)
    sources = [
        PricingSource(url=PRICING_URL, description="DeepSeek API pricing page（模型 & 价格）"),
        PricingSource(url=THINKING_URL, description="DeepSeek API thinking mode guide（思考模式）"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [
            context.fetch.get_text(PRICING_URL, cache_key="deepseek-pricing"),
            context.fetch.get_text(THINKING_URL, cache_key="deepseek-thinking-mode"),
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = next(document for document in documents if document.url == PRICING_URL)
        models = _models_from_page(document)
        thinking = next((document for document in documents if document.url == THINKING_URL), None)
        if thinking is not None:
            efforts, default = _reasoning_efforts(thinking)
            models = [
                model.model_copy(update={"reasoning_efforts": efforts, "default_reasoning_effort": default})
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


def _reasoning_efforts(document: RawDocument) -> tuple[list[ReasoningEffort], ReasoningEffort]:
    soup = BeautifulSoup(document.content, "html.parser")
    for table in soup.find_all("table"):
        rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all("td")] for tr in table.find_all("tr")]
        if not rows or _OPENAI_FORMAT_COLUMN not in rows[0]:
            continue
        column = rows[0].index(_OPENAI_FORMAT_COLUMN)
        row = next((row for row in rows if row and row[0].startswith(_EFFORT_ROW_LABEL)), None)
        if row is None or len(row) <= column:
            raise ValueError("DeepSeek thinking control table has no 思考强度控制 row")
        levels = _EFFORT_PARAMETER.fullmatch(row[column])
        default = _DEFAULT_EFFORT.search(" ".join(soup.get_text(" ").split()))
        if levels is None or default is None:
            raise ValueError("DeepSeek thinking guide lacks effort levels or the default effort")
        efforts = parse_reasoning_efforts(levels.group("list").split("/"))
        return efforts, parse_reasoning_efforts([default.group("level")])[0]
    raise ValueError("expected DeepSeek thinking control table")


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

        model_names = [_clean_model_name(name) for name in _expand(header[1:])]
        prices_by_model: list[dict[str, FlatPrice]] = [{} for _ in model_names]
        details_by_model: list[dict[str, str]] = [{} for _ in model_names]
        current_kind: str | None = None
        for cells in rows:
            metric_hit = next(
                (
                    (index, kind)
                    for index, (text, _span) in enumerate(cells)
                    for label, kind, _label in _PRICE_ROW_LABELS
                    if _strip_spaces(text) == _strip_spaces(label)
                ),
                None,
            )
            band_index = next(
                (
                    index
                    for index, (text, _span) in enumerate(cells)
                    if _strip_spaces(text) in {_PEAK_BAND_LABEL, _OFF_PEAK_BAND_LABEL}
                ),
                None,
            )
            if metric_hit is None and band_index is None:
                if cells and cells[0][0] in _DETAIL_ROW_LABELS:
                    key = _DETAIL_ROW_LABELS[cells[0][0]]
                    for model_index, value in enumerate(_expand(cells[1:])[: len(model_names)]):
                        details_by_model[model_index][key] = value
                continue

            if metric_hit is not None:
                current_kind = metric_hit[1]
            if current_kind is None:
                continue

            # The page restates every price per time-of-day band; only the peak
            # band is recorded, because the schema has no time dimension.
            if band_index is not None and _strip_spaces(cells[band_index][0]) != _PEAK_BAND_LABEL:
                continue
            value_index = band_index if band_index is not None else metric_hit[0]
            english_label = _PRICE_KIND_LABELS[current_kind]
            for model_index, value in enumerate(_expand(cells[value_index + 1 :])[: len(model_names)]):
                price = _price(value, document, english_label)
                if price is not None:
                    prices_by_model[model_index][current_kind] = price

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
                limits=ModelLimits(
                    context_tokens=parse_token_count(details["context_length"]),
                    max_output_tokens=_max_output_tokens(details["max_output_length"]),
                ),
                input_modalities=_input_modalities(details["image_understanding"]),
                metadata={"source_model_name": name, "model_version": details.get("model_version")},
            )
            for name, prices, details in zip(model_names, prices_by_model, details_by_model)
            if prices
        ]
    return []


def _max_output_tokens(value: str) -> int:
    # The output row reads "最大 384K"; the cap after "最大" is the limit.
    stripped = value.strip()
    if not stripped.startswith(_MAX_OUTPUT_PREFIX):
        raise ValueError(f"unexpected DeepSeek output length {value!r}")
    return parse_token_count(stripped.removeprefix(_MAX_OUTPUT_PREFIX))


def _input_modalities(value: str) -> list[Modality]:
    # DeepSeek's API takes text plus, for some models, images; the image row
    # therefore states the complete input surface.
    if value not in _IMAGE_SUPPORT:
        raise ValueError(f"unexpected DeepSeek image support {value!r}")
    return _IMAGE_SUPPORT[value]


def _clean_model_name(value: str) -> str:
    # Footnote markers render as "deepseek-flash (1)".
    return _MODEL_FOOTNOTE_PATTERN.sub("", value).strip()


def _strip_spaces(value: str) -> str:
    return "".join(value.split())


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
