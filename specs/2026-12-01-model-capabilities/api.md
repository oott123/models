# API

## 导出 JSON

`schema_version` 改为 `"1.1"`。每个模型新增 `limits` 和 `input_modalities` 两个键，位置在 `prices` 之后：

```json
{
  "id": "gpt-5",
  "name": "GPT-5",
  "aliases": [],
  "currency": "USD",
  "unit": "per_1m_tokens",
  "prices": {
    "input": {"type": "flat", "price": 1.25}
  },
  "limits": {
    "context_tokens": 400000,
    "max_input_tokens": 272000,
    "max_output_tokens": 128000
  },
  "input_modalities": ["text", "image"]
}
```

- `limits` 一定存在。值为 `None` 的项省略，没有任何数据时输出 `{}`。
- `input_modalities` 一定存在。没有数据时输出 `null`。
- 模态取值：`text`、`image`、`video`、`audio`、`pdf`，按这个顺序排列。

## schema（`core/schema.py`）

```python
SCHEMA_VERSION = "1.1"

MODALITIES = ("text", "image", "video", "audio", "pdf")
Modality = Literal["text", "image", "video", "audio", "pdf"]


class ModelLimits(PricingBaseModel):
    context_tokens: int | None = Field(default=None, gt=0)
    max_input_tokens: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)


class ModelPricing(PricingBaseModel):
    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    currency: Currency | None
    unit: Literal["per_1m_tokens"] = "per_1m_tokens"
    prices: PriceSet
    limits: ModelLimits = Field(default_factory=ModelLimits)
    input_modalities: list[Modality] | None = None
    metadata: dict[str, object] = Field(default_factory=dict)

    # 校验：input_modalities 非空、无重复，且顺序与 MODALITIES 一致；
    # 不满足时抛出 ValueError。


class PricingExport(PricingBaseModel):
    schema_version: Literal["1.1"] = SCHEMA_VERSION
    ...
```

## 解析辅助工具（`core/normalize.py`）

```python
def parse_token_count(text: str) -> int:
    """解析 "1,048,576"、"200K"、"1M"、"1.5M"、"384K tokens" 这类写法。

    K = 1_000，M = 1_000_000。无法解析时抛出 ValueError。
    """


def modality_list(values: Iterable[Modality]) -> list[Modality]:
    """去重，并按 MODALITIES 的顺序返回。"""


def map_modalities(values: Iterable[str], vocabulary: Mapping[str, Modality]) -> list[Modality]:
    """按插件提供的映射表把来源用词转换为 Modality，再经 modality_list 返回。

    遇到映射表之外的用词时抛出 ValueError。
    """
```

## 插件协议（`core/plugin.py`）

`PricingPlugin` 新增一个类属性：

```python
class PricingPlugin(Protocol):
    provider_id: str
    provider_name: str
    homepage: str
    sources: list[PricingSource]
    models_dev_providers: tuple[str, ...]
    ...
```

## models.dev（`core/models_dev.py`）

```python
MODELS_DEV_URL = "https://models.dev/api.json"


@dataclass(frozen=True)
class ModelsDevEntry:
    context_tokens: int | None
    max_input_tokens: int | None
    max_output_tokens: int | None
    input_modalities: list[Modality] | None


class ModelsDevCatalog:
    @classmethod
    def from_document(cls, document: RawDocument) -> ModelsDevCatalog:
        """解析 api.json。数据结构不符合预期或出现未知模态时抛出 ValueError。"""

    def lookup(self, model: ModelPricing, models_dev_providers: tuple[str, ...]) -> ModelsDevEntry | None:
        """依次按同提供商、厂商前缀、原厂集合三步查找。"""


class ModelsDevStatus(StrEnum):
    SUCCESS = "success"
    FAILED_FETCH = "failed_fetch"
    FAILED_PARSE = "failed_parse"


@dataclass(frozen=True)
class ModelsDevLoadResult:
    status: ModelsDevStatus
    catalog: ModelsDevCatalog | None = None
    error: str | None = None


def load_models_dev(context: PluginContext) -> ModelsDevLoadResult: ...


def enrich_provider(
    provider: ProviderPricing,
    catalog: ModelsDevCatalog,
    models_dev_providers: tuple[str, ...],
) -> ProviderPricing:
    """逐字段补全插件没有给出的 limits 和 input_modalities。"""
```

## CLI

命令行参数不变。`export` 的 stderr 在插件状态行之后增加一行 models.dev 状态：

```text
models-dev: success
models-dev: failed_fetch: <error>
models-dev: failed_parse: <error>
```

`--strict` 下 models.dev 失败时退出码为 1。

## 抓取层（`core/fetch.py`）

```python
class FetchError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None: ...
```

`status_code` 在 HTTP 错误时为响应状态码，网络错误时为 `None`。`RawDocument.url` 记录请求时的 URL。
