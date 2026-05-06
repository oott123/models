# 设计

## 目标

本项目实现一个 Python 命令行工具，从模型供应商公开网页或公开数据文件中抓取模型定价信息，解析为统一的 JSON 数据集。系统保留供应商原生货币，不在导出阶段做汇率换算。

## 架构

代码组织为一个 `models_pricing` 包，包含以下模块：

- `core/schema.py`：定义导出 JSON 的数据模型、价格类型、阶梯定价结构和校验逻辑。
- `core/plugin.py`：定义插件协议和插件执行上下文。
- `core/fetch.py`：提供 HTTP 获取、缓存、超时、重试和 User-Agent 设置。
- `core/normalize.py`：提供金额、token 单位、模型名称、货币代码的标准化工具。
- `core/export.py`：聚合插件结果并生成稳定排序的 JSON。
- `plugins/`：每个供应商一个插件模块，负责声明来源 URL、抓取方式和解析逻辑。
- `cli.py`：提供命令行入口。

数据流固定为：

1. CLI 选择要运行的插件。
2. 插件通过 `FetchClient` 获取公开页面或公开数据文件。
3. 插件使用 HTML 解析、JSON 解析、CSV 解析或正则提取定价数据。
4. 插件返回统一的 `ProviderPricing` 对象。
5. 聚合器执行 schema 校验、稳定排序、来源元数据补齐。
6. 导出器写入 JSON 文件或输出到 stdout。

## 插件模型

插件是普通 Python 模块，对外暴露一个 `Plugin` 类。每个插件只负责一个供应商或一个公开来源。插件不得直接处理 CLI 参数，不得绕过核心 fetch 层发起网络请求。

插件需要实现：

- `provider_id`：供应商稳定标识，例如 `openai`、`anthropic`。
- `provider_name`：供应商展示名称。
- `sources`：公开来源列表，包含 URL 和说明。
- `fetch(context)`：获取原始文档。
- `parse(raw_documents, context)`：解析并返回标准数据对象。

插件解析优先级为：

1. 供应商公开 JSON、CSV、Markdown 或结构化数据。
2. HTML 表格和语义化 DOM。
3. 页面文本中的稳定正则匹配。

系统不使用 Playwright、Selenium、Puppeteer 或其他无头浏览器。确有必须执行 JavaScript 才能得到价格的来源，插件应标记为 `unsupported_dynamic_source`，并在报告中说明原因，不生成猜测数据。

## 数据模型

导出顶层对象包含：

- `schema_version`：固定版本字符串。
- `generated_at`：ISO 8601 UTC 时间。
- `providers`：供应商数组。

每个供应商包含：

- `id`
- `name`
- `homepage`
- `sources`
- `models`

每个模型包含：

- `id`
- `name`
- `aliases`
- `currency`
- `unit`
- `prices`
- `metadata`

`currency` 使用 ISO 4217 货币代码。供应商使用非 ISO 货币或积分单位时，保留原始单位并在 `metadata.native_unit` 中记录，`currency` 使用 `null`。

`unit` 固定表示价格单位，第一版使用 `per_1m_tokens`。如果来源使用每 1K token、每 token 或其他单位，插件必须标准化为每 1M tokens 后输出，并在来源元数据里保留原始文本。

## 六类价格

`prices` 对象包含以下键：

- `input`
- `output`
- `cache_read`
- `cache_write`
- `cache_write_long`
- `implicit_cache_read`

每个价格键的值可以是 `null`、单个价格对象，或阶梯价格对象。缺失价格必须输出为 `null`，表示来源未公开该价格，不使用 `0` 表示未知。

## 阶梯定价

阶梯定价按输入 tokens 阶梯表达。阶梯对象包含：

- `type: "tiered"`
- `basis: "input_tokens"`
- `tiers`

每个 tier 包含：

- `min_input_tokens`：闭区间下限，整数。
- `max_input_tokens`：闭区间上限，整数或 `null`，`null` 表示无上限。
- `price`：该阶梯的价格数值。

非阶梯价格对象包含：

- `type: "flat"`
- `price`

所有金额使用 JSON number 表示。解析时使用 `Decimal` 计算，导出时转换为不会引入二进制浮点伪精度的十进制字符串再写入 JSON number。

## 来源和可追溯性

每个价格项记录：

- `source_url`
- `source_retrieved_at`
- `source_effective_date`
- `source_text`

`source_text` 保留足以人工核对的短文本片段，不保存整页正文。

## 第三方库

项目使用以下依赖：

- `httpx`：HTTP 获取，支持超时、重试基础封装和清晰错误。
- `beautifulsoup4`：HTML 表格和 DOM 解析。
- `pydantic`：定义和校验导出 schema，减少插件输出不一致。
- `typer`：实现 CLI，支持清晰的子命令和参数帮助。

这些依赖覆盖项目核心需求，避免引入浏览器自动化依赖。

## 错误处理

插件失败不会默认中断整个导出。聚合器收集每个插件的状态：

- `success`
- `failed_fetch`
- `failed_parse`
- `unsupported_dynamic_source`
- `schema_invalid`

CLI 默认在 stderr 输出失败摘要，并仍导出成功插件的数据。传入 `--strict` 时，任何插件失败都会使进程以非零状态退出。

## 测试策略

测试分为三类：

- schema 测试：验证 flat、tiered、缺失价格、货币、来源字段。
- 插件解析测试：使用本地 fixture HTML/JSON，不依赖实时网络。
- CLI 快照测试：验证导出 JSON 的稳定字段顺序和结构。

实时网络测试不作为默认测试套件的一部分。需要网络的检查作为手动命令或单独标记执行。
