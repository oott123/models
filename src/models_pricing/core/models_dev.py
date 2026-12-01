"""Fill model limits and input modalities from the models.dev catalog."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, TypeAdapter

from models_pricing.core.fetch import FetchError, RawDocument
from models_pricing.core.normalize import map_modalities, normalize_model_id, optional_token_count
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import MODALITIES, Modality, ModelPricing, ProviderPricing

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


class _Model(_CatalogModel):
    id: str
    limit: _Limit = _Limit()
    modalities: _Modalities = _Modalities()


class _Provider(_CatalogModel):
    models: dict[str, _Model]


_CATALOG_ADAPTER = TypeAdapter(dict[str, _Provider])


@dataclass(frozen=True)
class ModelsDevEntry:
    context_tokens: int | None
    max_input_tokens: int | None
    max_output_tokens: int | None
    input_modalities: list[Modality] | None


class ModelsDevCatalog:
    def __init__(self, providers: dict[str, dict[str, ModelsDevEntry]]) -> None:
        self._providers = providers

    @classmethod
    def from_document(cls, document: RawDocument) -> ModelsDevCatalog:
        catalog = _CATALOG_ADAPTER.validate_json(document.content)
        providers: dict[str, dict[str, ModelsDevEntry]] = {}
        for provider_id, provider in catalog.items():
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


def load_models_dev(context: PluginContext) -> ModelsDevLoadResult:
    try:
        document = context.fetch.get_text(MODELS_DEV_URL, cache_key="models-dev-api")
    except FetchError as exc:
        return ModelsDevLoadResult(ModelsDevStatus.FAILED_FETCH, error=str(exc))
    try:
        catalog = ModelsDevCatalog.from_document(document)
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
        }
    )


def _entry(model: _Model) -> ModelsDevEntry:
    return ModelsDevEntry(
        context_tokens=optional_token_count(model.limit.context),
        max_input_tokens=optional_token_count(model.limit.input),
        max_output_tokens=optional_token_count(model.limit.output),
        input_modalities=map_modalities(model.modalities.input, _MODALITIES) if model.modalities.input else None,
    )
