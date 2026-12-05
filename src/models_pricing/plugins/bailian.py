from __future__ import annotations

from models_pricing.core.fetch import RawDocument
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import PricingSource, ProviderPricing
from models_pricing.plugins._model_studio import ModelStudioSite, fetch_models, parse_models

MARKETPLACE_URL = "https://bailian.console.aliyun.com/cn-beijing/model/market"
SITE = ModelStudioSite(
    name="Alibaba Cloud Bailian",
    gateway_host="bailian-cs.console.aliyun.com",
    action="BroadScopeAspnGateway",
    region="cn-beijing",
    console_site="BAILIAN_ALIYUN",
    domain="bailian.console.aliyun.com",
    language="zh-CN",
    currency="CNY",
    token_unit="每百万tokens",
    cache_prefix="bailian",
)
MODELS_API_URL = SITE.models_api_url


class Plugin:
    provider_id = "bailian"
    provider_name = "Alibaba Cloud Bailian"
    homepage = "https://bailian.console.aliyun.com"
    models_dev_providers: tuple[str, ...] = ("alibaba-cn",)
    sources = [
        PricingSource(
            url=MODELS_API_URL,
            description=f"Bailian model marketplace API behind {MARKETPLACE_URL}",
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
