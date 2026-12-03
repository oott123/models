# API

## 导出 JSON

`schema_version` 改为 `"1.2"`。每个模型在 `input_modalities` 之后新增 `reasoning_efforts` 和 `default_reasoning_effort`：

```json
{
  "id": "gpt-5.5",
  "name": "GPT-5.5",
  "aliases": [],
  "currency": "USD",
  "unit": "per_1m_tokens",
  "prices": {},
  "limits": {"context_tokens": 400000},
  "input_modalities": ["text", "image"],
  "reasoning_efforts": ["none", "low", "medium", "high", "xhigh"],
  "default_reasoning_effort": "medium"
}
```

- 两个键一定存在。
- `reasoning_efforts`：`null` 表示不知道，`[]` 表示不能调节档位。
- 档位取值：`none`、`instant`、`minimal`、`low`、`medium`、`high`、`xhigh`、`max`，按这个顺序排列。
- `default_reasoning_effort`：`null` 或 `reasoning_efforts` 中的一个值。

## schema（`core/schema.py`）

```python
SCHEMA_VERSION = "1.2"

REASONING_EFFORTS = ("none", "instant", "minimal", "low", "medium", "high", "xhigh", "max")
ReasoningEffort = Literal["none", "instant", "minimal", "low", "medium", "high", "xhigh", "max"]


class ModelPricing(PricingBaseModel):
    ...
    input_modalities: list[Modality] | None = None
    reasoning_efforts: list[ReasoningEffort] | None = None
    default_reasoning_effort: ReasoningEffort | None = None
    metadata: dict[str, object] = Field(default_factory=dict)

    # 字段校验：reasoning_efforts 无重复，且顺序与 REASONING_EFFORTS 一致。
    # 模型校验：default_reasoning_effort 不为 None 时，reasoning_efforts
    # 必须是非空列表并包含该值。不满足时抛出 ValueError。


class PricingExport(PricingBaseModel):
    schema_version: Literal["1.2"] = SCHEMA_VERSION
    ...
```

## 解析辅助工具（`core/normalize.py`）

```python
def parse_reasoning_efforts(values: Iterable[str]) -> list[ReasoningEffort]:
    """校验每个值属于 REASONING_EFFORTS，检查不重复，按词表顺序返回。

    遇到未知值或重复值时抛出 ValueError。
    """
```

## models.dev（`core/models_dev.py`）

```python
@dataclass(frozen=True)
class ModelsDevEntry:
    context_tokens: int | None
    max_input_tokens: int | None
    max_output_tokens: int | None
    input_modalities: list[Modality] | None
    reasoning_efforts: list[ReasoningEffort] | None


class ModelsDevCatalog:
    @classmethod
    def from_document(cls, document: RawDocument, provider_ids: Collection[str]) -> ModelsDevCatalog:
        """只解析 provider_ids 中的提供商。

        提供商缺失、数据结构不符合预期、出现未知模态或未知档位时抛出 ValueError。
        """


def load_models_dev(context: PluginContext, provider_ids: Collection[str]) -> ModelsDevLoadResult: ...


def catalog_provider_ids(plugins: Iterable[PricingPlugin]) -> frozenset[str]:
    """返回插件的 models_dev_providers 与 ORIGIN_PROVIDERS 的并集。"""
```

`enrich_provider` 签名不变，合并规则见 design.md。

## CLI

命令行参数和 stderr 输出不变。`export` 调用 `load_models_dev(context, catalog_provider_ids(selected))`。
