from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from models_pricing.core.fetch import FetchClient, RawDocument
from models_pricing.core.schema import PricingSource, ProviderPricing


class PluginContext(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    fetch: FetchClient
    retrieved_at: datetime
    cache_dir: Path
    strict: bool = False


class PluginStatus(StrEnum):
    SUCCESS = "success"
    FAILED_FETCH = "failed_fetch"
    FAILED_PARSE = "failed_parse"
    UNSUPPORTED_DYNAMIC_SOURCE = "unsupported_dynamic_source"
    SCHEMA_INVALID = "schema_invalid"


class UnsupportedDynamicSource(RuntimeError):
    pass


class PricingPlugin(Protocol):
    provider_id: str
    provider_name: str
    homepage: str
    sources: list[PricingSource]
    models_dev_providers: tuple[str, ...]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        ...

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        ...


@dataclass(frozen=True)
class PluginExecutionResult:
    provider_id: str
    status: PluginStatus
    pricing: ProviderPricing | None = None
    error: str | None = None


def builtin_plugins() -> list[PricingPlugin]:
    from models_pricing.plugins import (
        AnthropicPlugin,
        BailianPlugin,
        CursorPlugin,
        DeepSeekPlugin,
        GooglePlugin,
        KimiPlugin,
        MinimaxPlugin,
        OpenAIPlugin,
        StepFunPlugin,
        SiliconFlowPlugin,
        OrcaRouterPlugin,
        QwenCloudPlugin,
        VercelPlugin,
        XAIPlugin,
        XiaomiPlugin,
        ZenMuxPlugin,
        ZhipuPlugin,
    )

    return [
        OpenAIPlugin(),
        AnthropicPlugin(),
        KimiPlugin(),
        ZhipuPlugin(),
        XiaomiPlugin(),
        StepFunPlugin(),
        MinimaxPlugin(),
        SiliconFlowPlugin(),
        DeepSeekPlugin(),
        ZenMuxPlugin(),
        OrcaRouterPlugin(),
        VercelPlugin(),
        CursorPlugin(),
        XAIPlugin(),
        GooglePlugin(),
        QwenCloudPlugin(),
        BailianPlugin(),
    ]


def select_plugins(provider_ids: list[str] | None = None) -> list[PricingPlugin]:
    plugins = builtin_plugins()
    if not provider_ids:
        return plugins
    requested = set(provider_ids)
    selected = [plugin for plugin in plugins if plugin.provider_id in requested]
    missing = requested - {plugin.provider_id for plugin in selected}
    if missing:
        raise ValueError(f"unknown provider id(s): {', '.join(sorted(missing))}")
    return selected
