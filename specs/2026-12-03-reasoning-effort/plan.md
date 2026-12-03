# 执行计划

## 1. schema、辅助工具和导出

- `core/schema.py`：
  - 新增 `REASONING_EFFORTS`、`ReasoningEffort`；
  - `ModelPricing` 增加 `reasoning_efforts`、`default_reasoning_effort`，以及 api.md 描述的字段校验和模型校验；
  - `SCHEMA_VERSION` 改为 `"1.2"`，`PricingExport.schema_version` 同步改为 `Literal["1.2"]`。
- `core/normalize.py`：新增 `parse_reasoning_efforts`。
- `core/export.py`：`_model_payload` 在 `input_modalities` 后输出两个新键。
- 测试：
  - `tests/test_schema.py` 覆盖 design.md 列出的 schema 用例；
  - `tests/test_normalize.py` 覆盖 `parse_reasoning_efforts`；
  - `tests/test_cli.py` 更新 `schema_version` 和模型键集合的断言。
- 更新 `README.md` 的 JSON Shape 一节：`schema_version` 改为 `1.2`，说明两个新字段、档位词表和 `null` / `[]` 的区别。
- 运行 `uv run pytest`。

## 2. models.dev 补全

- `core/models_dev.py`：
  - `_Model` 增加 `reasoning` 和 `reasoning_options`，新增 `_ReasoningOption`；
  - `ModelsDevEntry` 增加 `reasoning_efforts`，`_entry` 按 design.md 的规则取值；
  - `from_document` 增加 `provider_ids` 参数，只解析这些提供商，缺失时抛出 `ValueError`；
  - `load_models_dev` 增加 `provider_ids` 参数并透传；
  - 新增 `catalog_provider_ids(plugins)`；
  - `_enrich_model` 合并 `reasoning_efforts`：只在插件值为 `None` 时填写。
- `cli.py` 的 `export` 改为 `load_models_dev(context, catalog_provider_ids(selected))`。
- 测试：
  - 更新 `tests/test_models_dev.py` 和 `tests/test_cli.py` 中 `from_document` 的调用；
  - 新增 design.md 测试一节列出的 models.dev 用例。用例数据以内联 JSON 构造，现有 `tests/fixtures/models_dev/api.json` 不变（它已经只包含用到的提供商，并带有 `reasoning_options`）；
  - CLI 导出测试断言补全后的 `reasoning_efforts` 出现在导出 JSON 中。
- 运行 `uv run pytest`。

## 3. 已有文档里的数据

这一步只解析插件已经抓取的文档，不新增数据源：

- **xai**：`_model_details` 增加 `Reasoning`、`Reasoning efforts (supported)`、`Reasoning efforts (default)` 三行的解析。
  - 现有 fixture `xai/models/grok-4.5.md`：断言档位 `low, medium, high, xhigh`、默认 `high`；
  - 现有 fixture `xai/models/grok-4.20-0309-reasoning.md`：断言档位为 `None`。
- **openai**：`_model_details` 增加五种句式的解析。
  - 现有 fixture `gpt-5.md` 覆盖句式 1；
  - 新增详情页 fixture：`gpt-5.5.md`（句式 1，带 `(default)`）、`gpt-5.2-pro.md`（句式 2）、`gpt-5.3-codex.md`（句式 3）、`gpt-5-pro.md`（句式 4）；
  - 现有 `gpt-realtime-2.1.md` 断言档位为 `None`。
  - 新 fixture 加入 `scripts/download-fixtures.sh`。这四个模型都在 `models-all.md` fixture 的索引里。
- **minimax**：解析 `text-generation.md` 的 `### 思考深度档位（effort）` 一节。现有 fixture：断言 `minimax-m3-1-flash` 档位 `low, medium, high, xhigh, max`、默认 `max`，`minimax-m3` 为 `None`。
- **zhipu**：解析详情页的 `reasoning_effort` 参数表，并按模型总览页的链接分配给模型。
  - 新增 fixture `zhipu/model-text-glm-5.3.md`，加入 `scripts/download-fixtures.sh`；
  - 断言 `glm-5-3` 档位 `low, high, max`、默认 `max`；
  - 断言链接到现有 fixture `model-text-glm-4.md` 的 `glm-4-flashx-250414` 为 `None`。
- **vercel**：解析 `reasoning_options`。现有 fixture `vercel/models.json`：
  - 断言 `openai/gpt-5`（只有 effort）；
  - 断言 `alibaba/qwen-3-14b`（只有 toggle）为 `[]`；
  - 断言 `inception/mercury-3` 为 `instant, low, medium, high`；
  - 断言 `reasoning_options` 为 `null` 的 `alibaba/qwen3-coder-30b-a3b` 为 `None`。

每个插件运行一次 `uv run pytest`。

## 4. 新增官方数据源

每个提供商都要做同样几件事：

- 在 `sources` 中登记新 URL。
- 在 `fetch` 中抓取新文档，使用带提供商前缀的 `cache_key`。
- 在 `parse` 中按 URL 识别文档；文档缺失时不填写思考字段。
- 在 `scripts/download-fixtures.sh` 中加入下载步骤。
- 在 `tests/fixtures/<provider>/` 下保存 fixture，并在 `tests/test_plugins.py` 中断言。

各提供商：

- **anthropic**：
  - 新增 `effort.md`，fixture 为 `anthropic/effort.md`；
  - 默认值解析现有 `models-overview.md` 的 “Default effort” 行；
  - 断言 `claude-opus-5-5` 档位 `low, medium, high, xhigh, max`、默认 `medium`；
  - 断言 `claude-opus-4-6` 档位 `low, medium, high, max`、默认 `None`；
  - 断言 `claude-haiku-4-5` 为 `[]`；
  - 断言 `claude-opus-4-5` 通过去掉 `supportedModels` 中 `claude-opus-4-5-20251101` 的日期后缀，匹配到 `low, medium, high`。
- **google**：
  - 新增 `thinking.md.txt`，fixture 为 `google/thinking.md`；
  - 断言 `gemini-4-hydrogen` 档位 `low, medium, high, xhigh`、默认 `high`；
  - 断言 `gemini-2.5-flash-lite` 档位 `low, medium, high`、默认 `None`；
  - 断言表外模型 `gemini-2.5-pro` 为 `None`。
- **kimi**：
  - 新增 `models-overview.md`，fixture 为 `kimi/models-overview.md`；
  - 断言 `kimi-k3-1-pro` 档位 `low, high, max`、默认 `max`；
  - 断言 `kimi-k2-6` 为 `[]`；
  - 断言 `kimi-k2-7-code-highspeed` 通过“参数约束相同”句子得到 `[]`。
- **deepseek**：
  - 新增 `thinking_mode` 页面，fixture 为 `deepseek/thinking-mode.html`；
  - 断言 `deepseek-flash` 和 `deepseek-v4-pro` 档位均为 `low, high, max`、默认 `high`。
- **stepfun**：
  - 新增 `reasoning.md`，fixture 为 `stepfun/reasoning.md`；
  - 断言 `step-5` 档位 `low, medium, high, xhigh, max`（价格 fixture 里没有 `step-5`，直接对解析函数断言）；
  - 断言 `step-3-7-flash` 和 `step-5-preview` 档位 `low, medium, high`；
  - 断言 `step-3-5-flash` 档位 `low, high`；
  - 断言 `step-3-5-flash-2603` 为 `None`。

## 5. 收尾

- 运行 `uv run pytest`，确保全部通过。
- 运行 `uv run models-pricing export --output dist/pricing.json --pretty`，刷新分发 JSON。
- 检查 `dist/pricing.json`：
  - 确认 stderr 中所有插件和 models.dev 都是 `success`；
  - 统计各提供商 `reasoning_efforts` 为 `null`、`[]`、非空列表的模型数，以及 `default_reasoning_effort` 的填充数；
  - 抽查 OpenAI、Anthropic、Google 各两个模型的档位与官方文档一致。
