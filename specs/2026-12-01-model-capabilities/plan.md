# 执行计划

## 1. 修复 Anthropic 模型名

- 把 `plugins/anthropic.py` 的 `_clean_model_name` 改为删除所有“空白 + `([文字](链接))`”形式的注释。
- `_is_deprecated` 仍对原始单元格文本判断。
- 更新 `tests/test_plugins.py` 中 `test_anthropic_fixture_parse` 的断言：
  - Opus 4.1 的 id 是 `claude-opus-4-1`，名称是 `Claude Opus 4.1`；
  - `claude-mythos-5`、`claude-mythos-5-1`、`claude-mythos-5-2`、`claude-opus-4`、`claude-sonnet-4` 都存在；
  - 不存在带 `retired`、`limited-availability` 的 id。
- 运行 `uv run pytest`。

## 2. schema、辅助工具和导出

- `core/schema.py`：
  - 新增 `MODALITIES`、`Modality`、`ModelLimits`；
  - `ModelPricing` 增加 `limits` 和 `input_modalities`，并加上 `input_modalities` 校验；
  - `SCHEMA_VERSION` 改为 `"1.1"`，`PricingExport.schema_version` 同步改为 `Literal["1.1"]`。
- `core/normalize.py`：新增 `parse_token_count` 和 `modality_list`。
- `plugins/cursor.py` 和 `plugins/xai.py` 中各自的 token 数解析函数删除，改为调用 `parse_token_count`。
- `core/export.py` 的 `_model_payload` 增加 `limits` 和 `input_modalities` 的输出。
- 测试：
  - `tests/test_schema.py` 覆盖 `ModelLimits` 和 `input_modalities` 的校验；
  - `tests/test_normalize.py` 覆盖 `parse_token_count` 的各种写法和非法输入；
  - `tests/test_cli.py` 更新 `schema_version` 和模型键集合的断言。

## 3. 插件协议

- `core/plugin.py` 的 `PricingPlugin` 增加 `models_dev_providers: tuple[str, ...]`。
- 15 个插件按 design.md 的表格声明该属性。
- 更新 `AGENTS.md` 和 `README.md` 中插件需要提供的属性列表。
- 更新 `README.md` 的 JSON Shape 一节：`schema_version` 改为 `1.1`，说明 `limits` 和 `input_modalities`。

## 4. 已有数据的提供商

这一步的提供商不新增数据源，只把已有数据写入新字段，并删除 design.md 列出的那些 `metadata` 键：

- **vercel**：写入 `context_window`、`max_tokens`、`modalities.input`。
- **zenmux**：写入 `context_length`、`max_completion_tokens`；`input_modalities` 按逗号拆分，`file` 映射为 `pdf`。
- **orcarouter**：写入列表字段；有详情文档时，用详情的 `context_window`、`max_output` 覆盖列表值。
- **cursor**：写入 `contextWindow`、`supportsImage`。
- **kimi**：写入已解析的上下文窗口。
- **deepseek**：解析“上下文长度”“输出长度”“图像理解”三行。

每个插件在 `tests/test_plugins.py` 中用现有 fixture 断言至少一个模型的新字段。Cursor 额外覆盖 `contextWindow` 为 `"-"` 的模型。

## 5. 新增官方数据源

每个提供商都要做同样几件事：

- 在 `sources` 中登记新 URL。
- 在 `fetch` 中抓取新文档。抓取逐模型详情页时，使用以模型 id 区分的 `cache_key`。
- 在 `parse` 中按 URL 识别文档类型。
- 在 `scripts/download-fixtures.sh` 中加入下载步骤。逐模型详情页只下载测试需要的几个。
- 在 `tests/fixtures/<provider>/` 下保存 fixture，并在 `tests/test_plugins.py` 中断言。

各提供商：

- **xiaomi**：
  - 新增 `https://platform.xiaomimimo.com/api/v1/models`，fixture 为 `xiaomi/models.json`。
  - 断言 `mimo-v2-6-pro` 的上下文、最大输出和输入模态。
- **siliconflow**：
  - `scripts/download-fixtures.sh` 加入定价页下载，并保留页面脚本。
  - 用新下载的完整页面替换 `siliconflow/pricing.html`。
  - 解析内嵌的 `"models":[...]` 数组得到 `contextLen`。
  - 现有价格断言随线上数据变化同步更新。
  - 覆盖 `contextLen` 为 0 的模型。
- **minimax**：
  - 新增 `text-generation.md`，fixture 为 `minimax/text-generation.md`。
  - 断言 `minimax-m3` 的上下文。
- **anthropic**：
  - 新增 `models/overview.md`，fixture 为 `anthropic/models-overview.md`。
  - 断言一个当前模型（对比表）和一个旧模型（旧模型表）的上下文与最大输出。
- **openai**：
  - 新增 `models/all.md` 和逐模型详情页。
  - fixture 包括 `openai/models-all.md` 和 3 个详情页：一个有最大输入的模型、一个缺少最大输入的模型、一个没有 token 上限的图像模型。
  - 断言带日期的快照没有官方能力数据。
- **google**：
  - 新增 `models.md.txt` 和逐模型详情页。
  - fixture 包括 `google/models.md` 和 2 个详情页，分别覆盖新版和旧版标签格式。
- **xai**：
  - 新增逐模型详情页，fixture 包括 2 个详情页。
  - 断言输入模态取箭头左侧。
- **zhipu**：
  - 新增 `model-overview.md` 和 `text`、`vlm`、`free` 三类详情页。
  - fixture 包括 `zhipu/model-overview.md`、1 个纯文本模型详情页和 1 个视觉模型详情页。
  - 断言“文件”映射为 `pdf`。

## 6. models.dev 补全

- 按 api.md 实现 `core/models_dev.py`，包括：
  - 加载与解析；
  - 三步匹配；
  - 厂商前缀表和原厂集合；
  - 逐字段合并。
- 在 `scripts/download-fixtures.sh` 中下载 `https://models.dev/api.json`：
  - 用 `uv run python` 裁剪，只保留各插件 `models_dev_providers` 和原厂集合用到的提供商；
  - 保存为 `tests/fixtures/models_dev/api.json`。
- 新增 `tests/test_models_dev.py`，覆盖 design.md 测试一节列出的 models.dev 用例。
- 修改 `cli.py` 的 `export`：
  - 插件运行后调用 `load_models_dev`，在 stderr 输出状态；
  - 成功时对每个成功插件的结果调用 `enrich_provider`；
  - `--strict` 下 models.dev 失败时退出码为 1。
- `tests/test_cli.py` 新增导出测试：对插件和 `load_models_dev` 打桩，验证补全结果出现在导出 JSON 中，并验证 `--strict` 下 models.dev 失败时退出码为 1。

## 7. 收尾

- 运行 `uv run pytest`，确保全部通过。
- 运行 `uv run models-pricing export --output dist/pricing.json --pretty`，刷新分发 JSON。
- 检查 `dist/pricing.json`：
  - 统计各提供商四项字段的填充率；
  - 确认没有带链接注释的 Anthropic 模型 id。
