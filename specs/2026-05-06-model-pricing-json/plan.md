# 执行计划

## 1. 初始化包结构

- 创建 `src/models_pricing/` 包。
- 创建 `core/`、`plugins/`、`cli.py`。
- 在 `pyproject.toml` 中配置包发现、CLI entry point 和依赖。
- 保留 `main.py` 作为兼容入口或改为调用 CLI。

## 2. 实现 schema

- 使用 Pydantic 定义 `PricingSource`、`SourceRef`、`FlatPrice`、`TieredPrice`、`PriceTier`、`ModelPricing`、`ProviderPricing`、`PricingExport`。
- 固定六类价格字段，缺失价格输出 `null`。
- 实现阶梯校验：按 `min_input_tokens` 升序、无重叠、最后一阶允许 `max_input_tokens = null`。
- 实现金额 Decimal 标准化和 JSON number 输出。

## 3. 实现插件协议

- 定义 `PricingPlugin` Protocol。
- 定义 `PluginContext`、`RawDocument`、插件状态和插件执行结果。
- 实现内置插件发现函数。
- 实现按 provider id 过滤插件的逻辑。

## 4. 实现 fetch 层

- 使用 `httpx` 实现 `FetchClient`。
- 设置默认超时、User-Agent 和基础错误包装。
- 实现基于 URL/cache key 的文件缓存。
- 支持 `--cache-ttl`、`--no-cache` 和 `--cache-dir`。

## 5. 实现解析辅助工具

- 实现金额解析工具，支持 `$1.25`、`USD 1.25`、`€0.50` 等常见格式。
- 实现单位标准化工具，把 per token、per 1K tokens、per 1M tokens 统一到 `per_1m_tokens`。
- 实现 HTML 表格提取工具，基于 BeautifulSoup 返回结构化行。
- 实现模型 id 规范化工具，保留原始模型名到 metadata。

## 6. 实现导出器

- 聚合所有插件输出。
- 校验 schema。
- 按 provider id、model id、price kind 稳定排序。
- 写入 stdout 或 `--output`。
- 支持 `--pretty`。

## 7. 实现 CLI

- 使用 Typer 创建 `models-pricing export`。
- 使用 Typer 创建 `models-pricing list-providers`。
- 实现 `--strict` 失败策略。
- 在 stderr 输出插件执行摘要。

## 8. 添加首批插件骨架

- 添加 `plugins/openai.py` 插件骨架。
- 添加 `plugins/anthropic.py` 插件骨架。
- 每个插件包含来源 URL、fetch 方法和 fixture 驱动的 parse 方法。
- 对暂时无法稳定解析的价格字段输出 `null`，不得输出猜测值。

## 9. 添加测试

- 添加 schema 单元测试。
- 添加 normalize 单元测试。
- 添加插件 fixture 解析测试。
- 添加 CLI JSON 快照测试。
- 默认测试不访问网络。

## 10. 文档更新

- 更新 `README.md`，说明项目目标、安装、运行命令、插件开发方式和 JSON schema。
- 记录“不使用无头浏览器”的约束。
- 记录未知价格输出为 `null` 的语义。

## 验收标准

- `models-pricing list-providers --json` 能列出内置插件。
- `models-pricing export --pretty` 能输出符合 schema 的 JSON。
- JSON 输出包含六类价格键。
- 阶梯定价能按输入 tokens 表达并通过校验。
- 供应商原生货币被保留。
- 默认测试套件不需要网络即可通过。
- 代码库不引入 Playwright、Selenium、Puppeteer 或无头浏览器依赖。
