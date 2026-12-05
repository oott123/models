from __future__ import annotations

from models_pricing.core.fetch import RawDocument
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import PricingSource, ProviderPricing
from models_pricing.plugins._model_studio import ModelStudioSite, fetch_models, parse_models

MARKETPLACE_URL = "https://www.qwencloud.com/models?region=cn-beijing"
SITE = ModelStudioSite(
    name="Qwen Cloud",
    gateway_host="cn-beijing-cs-data.qwencloud.com",
    action="IntlBroadScopeAspnGateway",
    region="cn-beijing",
    console_site="CN_BEIJING_QWENCLOUD",
    domain="www.qwencloud.com",
    language="en-US",
    currency="USD",
    token_unit="Per 1M tokens",
    cache_prefix="qwencloud",
)
MODELS_API_URL = SITE.models_api_url


class Plugin:
    provider_id = "qwencloud"
    provider_name = "Qwen Cloud"
    homepage = "https://www.qwencloud.com"
    models_dev_providers: tuple[str, ...] = ("alibaba-cn",)
    sources = [
        PricingSource(
            url=MODELS_API_URL,
            description=f"Qwen Cloud model marketplace API behind {MARKETPLACE_URL}",
        ),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return fetch_models(SITE, context)

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        return ProviderPricing(
            id=self.provider_id,
            name=self.provider_name,
            homepage=self.homepage,
            sources=[
                PricingSource(
                    url=source.url,
                    description=source.description,
                    retrieved_at=documents[0].retrieved_at,
                )
                for source in self.sources
            ],
            models=parse_models(SITE, documents),
        )
