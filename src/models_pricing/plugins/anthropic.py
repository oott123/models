from __future__ import annotations

import re
from decimal import Decimal

from bs4 import BeautifulSoup

from models_pricing.core.fetch import RawDocument
from models_pricing.core.normalize import (
    normalize_model_id,
    normalize_price_per_1m_tokens,
    parse_amount,
    parse_reasoning_efforts,
    parse_token_count,
)
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelLimits,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    ReasoningEffort,
    TieredPrice,
)
from models_pricing.plugins._table import extract_html_or_markdown_tables

PRICING_URL = "https://platform.claude.com/docs/en/about-claude/pricing.md"
OPUS_URL = "https://www.anthropic.com/claude/opus"
MODELS_URL = "https://platform.claude.com/docs/en/about-claude/models/overview.md"
EFFORT_URL = "https://platform.claude.com/docs/en/build-with-claude/effort.md"

# The docs list prompt-length-dependent models (Claude Haiku 5.5) as two rows
# such as "Claude Haiku 5.5 (for prompts up to 100,000 tokens)" and
# "... (for prompts over 100,000 tokens)"; they are one model priced by input
# length, so the rows are merged into a single tiered entry.
_PROMPT_LENGTH_SUFFIX = re.compile(
    r"\s*\(?\s*for prompts (?P<kind>up to|over) (?P<limit>\d[\d,]*) tokens\s*\)?",
    flags=re.IGNORECASE,
)


# Feature rows of the models overview comparison table -> limit field.
_COMPARISON_ROWS = {"context window": "context_tokens", "max output": "max_output_tokens"}
_DEFAULT_EFFORT_ROW = "default effort"

# The effort page lists the models that accept effort in its frontmatter;
# pinned ids carry a date suffix ("claude-opus-4-5-20251101"). The levels table
# marks `max` and `xhigh` as available on "most models" and links to a paragraph
# that names a version floor for both levels plus the older models that only
# accept `max`: "Claude 4.7 and later models support both levels. The only
# other models that support `max` are A, B, and C. They don't support `xhigh`."
_SUPPORTED_MODELS_BLOCK = re.compile(r"^  supportedModels:\n(?P<items>(?:    - .+\n)+)", flags=re.M)
_SNAPSHOT_DATE_SUFFIX = re.compile(r"-\d{8}$")
_MAX_XHIGH_LINK = "#models-that-support-max-and-xhigh"
_MAX_XHIGH_LEVELS = {"max", "xhigh"}
_MAX_XHIGH_FLOOR = re.compile(r"Claude (?P<major>\d+)(?:\.(?P<minor>\d+))? and later models support both levels\.")
_MAX_ONLY = re.compile(r"The only other models that support `max` are (?P<names>.+?)\. They don.t support `xhigh`\.")
_MODEL_VERSION = re.compile(r"^claude-[a-z]+-(?P<major>\d+)(?:-(?P<minor>\d+))?$")
_NAME_LIST_SEPARATOR = re.compile(r",\s*(?:and\s+)?|\s+and\s+")
# The "Default effort level" section lists the exceptions and then states the
# default of every other model that accepts effort: "The following models
# default to `medium`:" followed by a bullet list of names, then "Every other
# [model that supports effort](...) defaults to `high`."
_DEFAULT_EFFORT_SECTION = re.compile(r"^#+ Default effort level\n(?P<body>.*?)(?=^#|\Z)", flags=re.M | re.S)
_DEFAULT_EFFORT_LIST = re.compile(
    r"The following models default to `(?P<level>\w+)`:\s*\n(?P<items>(?:\s*[*-] .+\n)+)",
)
_DEFAULT_EFFORT_OTHERS = re.compile(
    r"Every other \[?model that supports effort\]?(?:\([^)]*\))? defaults to `(?P<level>\w+)`",
)


class Plugin:
    provider_id = "anthropic"
    provider_name = "Anthropic"
    homepage = "https://www.anthropic.com"
    models_dev_providers: tuple[str, ...] = ("anthropic",)
    sources = [
        PricingSource(url=PRICING_URL, description="Anthropic Claude pricing documentation"),
        PricingSource(url=OPUS_URL, description="Anthropic Claude Opus model page"),
        PricingSource(url=MODELS_URL, description="Anthropic Claude models overview"),
        PricingSource(url=EFFORT_URL, description="Anthropic Claude effort documentation"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [
            context.fetch.get_text(PRICING_URL, cache_key="anthropic-pricing"),
            context.fetch.get_text(OPUS_URL, cache_key="anthropic-opus"),
            context.fetch.get_text(MODELS_URL, cache_key="anthropic-models-overview"),
            context.fetch.get_text(EFFORT_URL, cache_key="anthropic-effort"),
        ]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        models: dict[str, ModelPricing] = {}
        tiered_rows: dict[str, list[tuple[tuple[int, int | None], dict[str, str], str]]] = {}
        tiered_documents: dict[str, RawDocument] = {}
        for document in documents:
            if document.url in (MODELS_URL, EFFORT_URL):
                continue
            for table in extract_html_or_markdown_tables(document.content):
                for row in table:
                    normalized_row = {_normalize_header(key): value for key, value in row.items()}
                    source_model_name = normalized_row.get("model", "").strip()
                    if not source_model_name or "base input tokens" not in normalized_row:
                        continue

                    model_name, prompt_bounds = _split_prompt_length_suffix(source_model_name)
                    if prompt_bounds is not None:
                        tiered_documents.setdefault(model_name, document)
                        tiered_rows.setdefault(model_name, []).append((prompt_bounds, normalized_row, source_model_name))
                        continue

                    model_id = normalize_model_id(model_name)
                    prices = PriceSet(
                        input=_price(normalized_row.get("base input tokens"), document, "Base Input Tokens"),
                        output=_price(normalized_row.get("output tokens"), document, "Output Tokens"),
                        cache_read=_cache_read_price(normalized_row, document),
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
                            "source_model_name": source_model_name,
                            "source_columns": {key: value for key, value in normalized_row.items() if value},
                            **({"deprecated": True} if _is_deprecated(source_model_name) else {}),
                        },
                    )
            _parse_opus_page(models, document)

        for model_name, rows in tiered_rows.items():
            merged = _merge_prompt_length_rows(model_name, rows, tiered_documents[model_name])
            if merged is not None:
                models[merged.id] = merged

        overview = next((document for document in documents if document.url == MODELS_URL), None)
        if overview is not None:
            limits = _model_limits(overview)
            models = {
                model_id: model.model_copy(update={"limits": limits[model_id]}) if model_id in limits else model
                for model_id, model in models.items()
            }

        effort = next((document for document in documents if document.url == EFFORT_URL), None)
        if effort is not None:
            levels = _effort_levels(effort)
            defaults = _effort_page_defaults(effort, levels)
            if overview is not None:
                # The overview's "Default effort" row covers only the latest
                # models; it must agree with the effort page.
                for model_id, level in _default_efforts(overview).items():
                    if defaults.get(model_id, level) != level:
                        raise ValueError(
                            f"conflicting default effort for {model_id!r}: {defaults[model_id]} vs {level}"
                        )
                    defaults[model_id] = level
            # Models the effort page does not list do not accept effort.
            models = {
                model_id: model.model_copy(
                    update={
                        "reasoning_efforts": levels.get(model_id, []),
                        "default_reasoning_effort": defaults.get(model_id),
                    }
                )
                for model_id, model in models.items()
            }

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
            models=list(models.values()),
        )


def _model_limits(document: RawDocument) -> dict[str, ModelLimits]:
    # The overview carries limits in two shapes: a comparison table of the
    # latest models (one row per feature, one column per model) and a table of
    # all models with "Capabilities: ..." columns.
    values: dict[str, dict[str, int]] = {}
    for table in extract_html_or_markdown_tables(document.content):
        for row in table:
            normalized_row = {_normalize_header(key): value for key, value in row.items()}
            if "capabilities: context window" in normalized_row:
                _record_limits(
                    values,
                    normalized_row.get("model", ""),
                    normalized_row["capabilities: context window"],
                    normalized_row.get("capabilities: max output"),
                )
                continue
            label_header, label = next(iter(row.items()))
            field = _COMPARISON_ROWS.get(_normalize_header(_clean_model_name(label)))
            if field is None:
                continue
            for model_name, value in row.items():
                if model_name != label_header:
                    _record_limit(values, model_name, field, value)
    return {model_id: ModelLimits(**fields) for model_id, fields in values.items()}


def _default_efforts(document: RawDocument) -> dict[str, ReasoningEffort]:
    defaults: dict[str, ReasoningEffort] = {}
    for table in extract_html_or_markdown_tables(document.content):
        for row in table:
            label_header, label = next(iter(row.items()))
            if _normalize_header(_clean_model_name(label)) != _DEFAULT_EFFORT_ROW:
                continue
            for model_name, value in row.items():
                if model_name != label_header:
                    model_id = normalize_model_id(_clean_model_name(model_name))
                    defaults[model_id] = parse_reasoning_efforts([value.strip().strip("`")])[0]
    return defaults


def _effort_page_defaults(
    document: RawDocument,
    levels: dict[str, list[ReasoningEffort]],
) -> dict[str, ReasoningEffort]:
    section = _DEFAULT_EFFORT_SECTION.search(document.content)
    if section is None:
        raise ValueError("Anthropic effort page has no default effort level section")
    body = section.group("body")
    others = _DEFAULT_EFFORT_OTHERS.search(body)
    if others is None:
        raise ValueError("Anthropic effort page does not state the default effort of other models")
    other_level = parse_reasoning_efforts([others.group("level")])[0]
    defaults = {model_id: other_level for model_id in levels}
    for listed in _DEFAULT_EFFORT_LIST.finditer(body):
        level = parse_reasoning_efforts([listed.group("level")])[0]
        for line in listed.group("items").splitlines():
            model_id = normalize_model_id(_clean_model_name(line.strip().lstrip("*-").strip()))
            if model_id not in levels:
                raise ValueError(f"Anthropic effort page names unsupported default effort model {model_id!r}")
            defaults[model_id] = level
    for model_id, level in defaults.items():
        if level not in levels[model_id]:
            raise ValueError(f"Anthropic default effort {level!r} is not a level of {model_id!r}")
    return defaults


def _effort_levels(document: RawDocument) -> dict[str, list[ReasoningEffort]]:
    block = _SUPPORTED_MODELS_BLOCK.search(document.content)
    if block is None:
        raise ValueError("Anthropic effort page has no supportedModels list")
    supported = [
        normalize_model_id(_SNAPSHOT_DATE_SUFFIX.sub("", line.strip().removeprefix("- ")))
        for line in block.group("items").splitlines()
    ]
    levels: dict[str, list[str]] = {model_id: [] for model_id in supported}
    floor = _MAX_XHIGH_FLOOR.search(document.content)
    max_only = _MAX_ONLY.search(document.content)
    if floor is None or max_only is None:
        raise ValueError("Anthropic effort page has no max/xhigh model support paragraph")
    min_version = (int(floor.group("major")), int(floor.group("minor") or 0))
    max_only_ids = [normalize_model_id(name) for name in _NAME_LIST_SEPARATOR.split(max_only.group("names"))]
    for model_id in max_only_ids:
        if model_id not in levels:
            raise ValueError(f"Anthropic effort page names unsupported max-only model {model_id!r}")
    rows = [
        row
        for table in extract_html_or_markdown_tables(document.content)
        for row in table
        if {"Level", "Description"} <= row.keys()
    ]
    if not rows:
        raise ValueError("Anthropic effort page has no effort levels table")
    for row in rows:
        level = row["Level"].strip().strip("`")
        if _MAX_XHIGH_LINK not in row["Description"]:
            model_ids = supported
        elif level in _MAX_XHIGH_LEVELS:
            model_ids = [
                model_id
                for model_id in supported
                if _model_version(model_id) >= min_version or (level == "max" and model_id in max_only_ids)
            ]
        else:
            raise ValueError(f"Anthropic effort level {level!r} links to the max/xhigh support paragraph")
        for model_id in model_ids:
            levels[model_id].append(level)
    return {model_id: parse_reasoning_efforts(values) for model_id, values in levels.items()}


def _model_version(model_id: str) -> tuple[int, int]:
    # Ids without a version number (e.g. "claude-mythos-preview") rank below
    # every floor; the support paragraph names them explicitly instead.
    match = _MODEL_VERSION.match(model_id)
    if match is None:
        return (0, 0)
    return (int(match.group("major")), int(match.group("minor") or 0))


def _record_limits(values: dict[str, dict[str, int]], model_name: str, context: str, max_output: str | None) -> None:
    _record_limit(values, model_name, "context_tokens", context)
    if max_output is not None:
        _record_limit(values, model_name, "max_output_tokens", max_output)


def _record_limit(values: dict[str, dict[str, int]], model_name: str, field: str, value: str) -> None:
    model_id = normalize_model_id(_clean_model_name(model_name))
    amount = parse_token_count(value)
    recorded = values.setdefault(model_id, {})
    if recorded.get(field, amount) != amount:
        raise ValueError(f"conflicting {field} for {model_name!r}: {recorded[field]} vs {amount}")
    recorded[field] = amount


def _split_prompt_length_suffix(source_model_name: str) -> tuple[str, tuple[int, int | None] | None]:
    cleaned = _clean_model_name(source_model_name)
    match = _PROMPT_LENGTH_SUFFIX.search(cleaned)
    if not match:
        return cleaned, None
    limit = int(match.group("limit").replace(",", ""))
    if match.group("kind").lower() == "up to":
        # "up to N tokens" is inclusive: the tier closes at N.
        bounds: tuple[int, int | None] = (0, limit)
    else:
        # "over N tokens" starts at N + 1 and is unbounded.
        bounds = (limit + 1, None)
    return cleaned[: match.start()].strip(), bounds


def _merge_prompt_length_rows(
    model_name: str,
    rows: list[tuple[tuple[int, int | None], dict[str, str], str]],
    document: RawDocument,
) -> ModelPricing | None:
    rows.sort(key=lambda item: item[0][0])

    def tiers_for(value_of) -> list[tuple[int, int | None, Decimal]]:
        collected: list[tuple[int, int | None, Decimal]] = []
        for bounds, normalized_row, _ in rows:
            amount = _amount(value_of(normalized_row))
            if amount is not None:
                collected.append((bounds[0], bounds[1], amount))
        return collected

    prices = PriceSet(
        input=_price_from_tiers(tiers_for(lambda row: row.get("base input tokens")), document, "Base Input Tokens"),
        output=_price_from_tiers(tiers_for(lambda row: row.get("output tokens")), document, "Output Tokens"),
        cache_read=_price_from_tiers(tiers_for(_cache_read_value), document, "Cache Hits & Refreshes"),
        cache_write=_price_from_tiers(tiers_for(lambda row: row.get("5m cache writes")), document, "5m Cache Writes"),
        cache_write_long=_price_from_tiers(tiers_for(lambda row: row.get("1h cache writes")), document, "1h Cache Writes"),
        implicit_cache_read=None,
    )
    if prices.input is None and prices.output is None:
        return None

    return ModelPricing(
        id=normalize_model_id(model_name),
        name=model_name,
        aliases=[],
        currency="USD",
        prices=prices,
        metadata={
            "source_model_name": ", ".join(source_name for _, _, source_name in rows),
            "source_columns": [
                {key: value for key, value in normalized_row.items() if value}
                for _, normalized_row, _ in rows
            ],
            "tiered_by_prompt_length": True,
        },
    )


def _price_from_tiers(
    collected: list[tuple[int, int | None, Decimal]],
    document: RawDocument,
    label: str,
) -> FlatPrice | TieredPrice | None:
    if not collected:
        return None
    if len(collected) == 1 or len({amount for _, _, amount in collected}) == 1:
        return FlatPrice(
            price=collected[0][2],
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {', '.join(f'${amount} / MTok' for _, _, amount in collected)}",
        )
    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: tiered by prompt length",
        basis="input_tokens",
        tiers=[
            PriceTier(min_input_tokens=min_tokens, max_input_tokens=max_tokens, price=amount)
            for min_tokens, max_tokens, amount in collected
        ],
    )


def _normalize_header(value: str) -> str:
    return " ".join(value.lower().replace("\xa0", " ").split())


def _cache_read_value(normalized_row: dict[str, str]) -> str | None:
    # The docs table has carried "Cache Hits & Refreshes", "Cache Hits" and
    # "Cache Hits and refreshes" for this column; match the prefix so a rewording
    # cannot silently drop the cache read price.
    for header, value in normalized_row.items():
        if header.startswith("cache hits"):
            return value
    return normalized_row.get("cache read")


def _cache_read_price(normalized_row: dict[str, str], document: RawDocument) -> FlatPrice | None:
    return _price(_cache_read_value(normalized_row), document, "Cache Hits & Refreshes")


def _amount(value: str | None) -> Decimal | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped or stripped in {"-", "—", "N/A"}:
        return None
    try:
        return normalize_price_per_1m_tokens(parse_amount(stripped), stripped)
    except ValueError:
        return None


def _clean_model_name(value: str) -> str:
    # Model cells carry status notes as linked parentheticals, e.g.
    # "Claude Opus 4.1 ([retired, except on ...](...))" or
    # "Claude Mythos 5 ([limited availability](...))"; they are not part of the
    # model name.
    cleaned = re.sub(r"\s*\(\[[^\]]+\]\([^)]+\)\)", "", value)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    return " ".join(cleaned.split())


def _is_deprecated(value: str) -> bool:
    # The table has labelled withdrawn models as both "deprecated" and
    # "retired"; either wording means the model is no longer generally served.
    lowered = value.lower()
    return "deprecated" in lowered or "retired" in lowered


def _parse_opus_page(models: dict[str, ModelPricing], document: RawDocument) -> None:
    if "anthropic.com/claude/opus" not in document.url:
        return
    text = " ".join(BeautifulSoup(document.content, "html.parser").get_text(" ").split())
    match = re.search(
        r"Claude Opus 5.*?starts at \$(?P<input>\d+(?:\.\d+)?) per million input tokens and \$(?P<output>\d+(?:\.\d+)?) per million output tokens",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return
    model_name = "Claude Opus 5"
    model_id = normalize_model_id(model_name)
    if model_id in models:
        # The pricing.md table already carries the full price set (input,
        # output, and cache tiers); the Opus landing page only states the
        # base input/output rates, so it must not overwrite richer data.
        return
    models[model_id] = ModelPricing(
        id=model_id,
        name=model_name,
        aliases=[],
        currency="USD",
        prices=PriceSet(
            input=_price(f"${match.group('input')} / MTok", document, "Base Input Tokens"),
            output=_price(f"${match.group('output')} / MTok", document, "Output Tokens"),
        ),
        metadata={"source_model_name": model_name, "source_text": match.group(0)},
    )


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
