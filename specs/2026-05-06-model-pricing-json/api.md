# API

## CLI

### `models-pricing export`

抓取并导出模型定价 JSON。

参数：

- `--provider <id>`：只运行指定供应商插件，可重复传入。
- `--all`：运行所有可用插件。未传 `--provider` 时默认等同于 `--all`。
- `--output <path>`：输出 JSON 文件路径。未传时输出到 stdout。
- `--cache-dir <path>`：HTTP 缓存目录，默认 `.cache/models-pricing`。
- `--cache-ttl <seconds>`：缓存有效期，默认 86400 秒。
- `--no-cache`：跳过读取缓存并刷新请求。
- `--strict`：任何插件失败时返回非零退出码。
- `--pretty`：输出缩进 JSON。

示例：

```bash
models-pricing export --provider openai --provider anthropic --output pricing.json --pretty
```

### `models-pricing list-providers`

列出已安装插件。

参数：

- `--json`：以 JSON 输出插件列表。

## Python 插件协议

```python
from typing import Protocol

class PricingPlugin(Protocol):
    provider_id: str
    provider_name: str
    homepage: str
    sources: list[PricingSource]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        ...

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        ...
```

## 插件上下文

```python
class PluginContext(BaseModel):
    fetch: FetchClient
    retrieved_at: datetime
    cache_dir: Path
    strict: bool = False
```

## HTTP 获取 API

```python
class FetchClient:
    def get_text(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
    ) -> RawDocument:
        ...

    def get_json(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
    ) -> RawDocument:
        ...
```

## 导出 JSON Schema

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-05-06T00:00:00Z",
  "providers": [
    {
      "id": "provider-id",
      "name": "Provider Name",
      "homepage": "https://example.com",
      "sources": [
        {
          "url": "https://example.com/pricing",
          "retrieved_at": "2026-05-06T00:00:00Z",
          "description": "Pricing page"
        }
      ],
      "models": [
        {
          "id": "model-id",
          "name": "Model Name",
          "aliases": [],
          "currency": "USD",
          "unit": "per_1m_tokens",
          "prices": {
            "input": {
              "type": "flat",
              "price": 1.25,
              "source_url": "https://example.com/pricing",
              "source_retrieved_at": "2026-05-06T00:00:00Z",
              "source_effective_date": null,
              "source_text": "$1.25 / 1M input tokens"
            },
            "output": {
              "type": "tiered",
              "basis": "input_tokens",
              "tiers": [
                {
                  "min_input_tokens": 0,
                  "max_input_tokens": 200000,
                  "price": 10.0
                },
                {
                  "min_input_tokens": 200001,
                  "max_input_tokens": null,
                  "price": 20.0
                }
              ],
              "source_url": "https://example.com/pricing",
              "source_retrieved_at": "2026-05-06T00:00:00Z",
              "source_effective_date": null,
              "source_text": "tiered by input tokens"
            },
            "cache_read": null,
            "cache_write": null,
            "cache_write_long": null,
            "implicit_cache_read": null
          },
          "metadata": {
            "source_model_name": "Model Name"
          }
        }
      ]
    }
  ]
}
```

## 价格类型

```python
PriceKind = Literal[
    "input",
    "output",
    "cache_read",
    "cache_write",
    "cache_write_long",
    "implicit_cache_read",
]
```

## 插件发现

第一版从内置 `models_pricing.plugins` 包发现插件。每个插件模块在 `__all__` 中导出 `Plugin`。

后续版本通过 Python entry points 扩展外部插件：

```toml
[project.entry-points."models_pricing.plugins"]
openai = "models_pricing_openai:Plugin"
```
