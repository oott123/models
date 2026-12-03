"""Fill model limits, input modalities and effort levels from the models.dev catalog."""
from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter

from models_pricing.core.fetch import FetchError, RawDocument
from models_pricing.core.normalize import (
    map_modalities,
    normalize_model_id,
    optional_token_count,
    parse_reasoning_efforts,
)
from models_pricing.core.plugin import PluginContext, PricingPlugin
from models_pricing.core.schema import MODALITIES, Modality, ModelPricing, ProviderPricing, ReasoningEffort

MODELS_DEV_URL = "https://models.dev/api.json"

# Model id prefixes (after normalize_model_id) naming the vendor that trained
# the model, mapped to that vendor's models.dev provider. Routers prefix ids
# with the vendor ("anthropic/claude-sonnet-4.5" -> "anthropic-claude-sonnet-4-5").
VENDOR_PREFIXES: dict[str, str] = {
    "anthropic": "anthropic",
    "openai": "openai",
    "google": "google",
    "x-ai": "xai",
    "xai": "xai",
    "deepseek": "deepseek",
    "deepseek-ai": "deepseek",
    "moonshotai": "moonshotai",
    "minimax": "minimax",
    "z-ai": "zhipuai",
    "zai": "zhipuai",
    "zai-org": "zhipuai",
    "thudm": "zhipuai",
    "xiaomi": "xiaomi",
    "stepfun": "stepfun",
    "stepfun-ai": "stepfun",
    "qwen": "alibaba",
    "alibaba": "alibaba",
    "mistralai": "mistral",
    "mistral": "mistral",
}
ORIGIN_PROVIDERS: tuple[str, ...] = tuple(dict.fromkeys(VENDOR_PREFIXES.values()))

_MODALITIES: dict[str, Modality] = {modality: modality for modality in MODALITIES}


class _CatalogModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Limit(_CatalogModel):
    context: int | None = None
    input: int | None = None
    output: int | None = None


class _Modalities(_CatalogModel):
    input: list[str] = []


class _ReasoningOption(_CatalogModel):
    type: Literal["effort", "toggle", "budget_tokens"]
    values: list[str] | None = None


class _Model(_CatalogModel):
    id: str
    limit: _Limit = _Limit()
    modalities: _Modalities = _Modalities()
    reasoning: bool | None = None
    reasoning_options: list[_ReasoningOption] | None = None


class _Provider(_CatalogModel):
    models: dict[str, _Model]


_CATALOG_ADAPTER = TypeAdapter(dict[str, object])


@dataclass(frozen=True)
class ModelsDevEntry:
    context_tokens: int | None
    max_input_tokens: int | None
    max_output_tokens: int | None
    input_modalities: list[Modality] | None
    reasoning_efforts: list[ReasoningEffort] | None


class ModelsDevCatalog:
    def __init__(self, providers: dict[str, dict[str, ModelsDevEntry]]) -> None:
        self._providers = providers

    @classmethod
    def from_document(cls, document: RawDocument, provider_ids: Collection[str]) -> ModelsDevCatalog:
        catalog = _CATALOG_ADAPTER.validate_json(document.content)
        providers: dict[str, dict[str, ModelsDevEntry]] = {}
        # Providers outside the lookup set are never consulted, and some of
        # them use values outside our vocabularies, so they are not parsed.
        for provider_id in sorted(provider_ids):
            if provider_id not in catalog:
                raise ValueError(f"models.dev has no provider {provider_id!r}")
            provider = _Provider.model_validate(catalog[provider_id])
            index: dict[str, ModelsDevEntry] = {}
            for model in provider.models.values():
                index.setdefault(normalize_model_id(model.id), _entry(model))
            providers[provider_id] = index
        return cls(providers)

    def lookup(self, model: ModelPricing, models_dev_providers: tuple[str, ...]) -> ModelsDevEntry | None:
        keys = list(dict.fromkeys(normalize_model_id(key) for key in [model.id, *model.aliases]))

        for provider_id in models_dev_providers:
            entry = self._find(provider_id, keys)
            if entry is not None:
                return entry

        for key in keys:
            for prefix in sorted(VENDOR_PREFIXES, key=len, reverse=True):
                if key.startswith(f"{prefix}-"):
                    entry = self._find(VENDOR_PREFIXES[prefix], [key.removeprefix(f"{prefix}-")])
                    if entry is not None:
                        return entry
                    break

        hits = {
            provider_id: entry
            for provider_id in ORIGIN_PROVIDERS
            if (entry := self._find(provider_id, keys)) is not None
        }
        # A bare id found under several vendors cannot be attributed safely.
        return next(iter(hits.values())) if len(hits) == 1 else None

    def _find(self, provider_id: str, keys: list[str]) -> ModelsDevEntry | None:
        index = self._providers.get(provider_id, {})
        return next((index[key] for key in keys if key in index), None)


class ModelsDevStatus(StrEnum):
    SUCCESS = "success"
    FAILED_FETCH = "failed_fetch"
    FAILED_PARSE = "failed_parse"


@dataclass(frozen=True)
class ModelsDevLoadResult:
    status: ModelsDevStatus
    catalog: ModelsDevCatalog | None = None
    error: str | None = None


def catalog_provider_ids(plugins: Iterable[PricingPlugin]) -> frozenset[str]:
    return frozenset(ORIGIN_PROVIDERS).union(*(plugin.models_dev_providers for plugin in plugins))


def load_models_dev(context: PluginContext, provider_ids: Collection[str]) -> ModelsDevLoadResult:
    try:
        document = context.fetch.get_text(MODELS_DEV_URL, cache_key="models-dev-api")
    except FetchError as exc:
        return ModelsDevLoadResult(ModelsDevStatus.FAILED_FETCH, error=str(exc))
    try:
        catalog = ModelsDevCatalog.from_document(document, provider_ids)
    except ValueError as exc:
        return ModelsDevLoadResult(ModelsDevStatus.FAILED_PARSE, error=str(exc))
    return ModelsDevLoadResult(ModelsDevStatus.SUCCESS, catalog=catalog)


def enrich_provider(
    provider: ProviderPricing,
    catalog: ModelsDevCatalog,
    models_dev_providers: tuple[str, ...],
) -> ProviderPricing:
    return provider.model_copy(
        update={"models": [_enrich_model(model, catalog, models_dev_providers) for model in provider.models]}
    )


def _enrich_model(
    model: ModelPricing,
    catalog: ModelsDevCatalog,
    models_dev_providers: tuple[str, ...],
) -> ModelPricing:
    entry = catalog.lookup(model, models_dev_providers)
    if entry is None:
        return model
    limits = model.limits
    # Provider-published values win; models.dev only fills what is missing.
    return ModelPricing.model_validate(
        {
            **model.model_dump(),
            "limits": {
                "context_tokens": limits.context_tokens or entry.context_tokens,
                "max_input_tokens": limits.max_input_tokens or entry.max_input_tokens,
                "max_output_tokens": limits.max_output_tokens or entry.max_output_tokens,
            },
            "input_modalities": model.input_modalities or entry.input_modalities,
            # [] is a published "not adjustable", so only None is filled.
            "reasoning_efforts": (
                model.reasoning_efforts if model.reasoning_efforts is not None else entry.reasoning_efforts
            ),
        }
    )


def _entry(model: _Model) -> ModelsDevEntry:
    return ModelsDevEntry(
        context_tokens=optional_token_count(model.limit.context),
        max_input_tokens=optional_token_count(model.limit.input),
        max_output_tokens=optional_token_count(model.limit.output),
        input_modalities=map_modalities(model.modalities.input, _MODALITIES) if model.modalities.input else None,
        reasoning_efforts=_reasoning_efforts(model),
    )


def _reasoning_efforts(model: _Model) -> list[ReasoningEffort] | None:
    if model.reasoning is False:
        return []
    if model.reasoning is None or model.reasoning_options is None:
        return None
    efforts = [option.values for option in model.reasoning_options if option.type == "effort"]
    if not efforts:
        return []
    if len(efforts) > 1 or efforts[0] is None:
        raise ValueError(f"models.dev model {model.id!r} has malformed effort options")
    return parse_reasoning_efforts(efforts[0])
