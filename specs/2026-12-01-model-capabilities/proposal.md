# 模型上下文、输出上限与输入模态数据

## 原始需求

> 你看看目前的提供商的网页接口，有没有提供模型上下文大小、最大输入、最大输出、模型模态能力支持（是否支持图片/视频输入）。我想扩展模型数据，使之包括这些内容。
>
> 如果没有的，多大程度能和 models.dev 补齐？
>
> 按你建议写，要修的那个 anthropic 的问题也顺手修掉

“你建议”指调研后给出的方案：

1. schema 增加模型上下文、最大输入、最大输出和输入模态字段；最大输入可以为空，不用上下文代替。
2. 优先使用各提供商官方页面或接口的数据。
3. 官方没有给出的字段，用 models.dev 补齐。

“anthropic 的问题”指 Anthropic 插件把定价表模型名后面的链接注释拼进了模型 id，例如 `claude-opus-4-1-retired-except-on-claude-models-on-google-cloud-google-managed-and-bedrock`、`claude-mythos-5-limited-availability`。

## 补充决定

- models.dev 数据在导出时在线抓取，和插件一样走 `FetchClient` 与缓存；测试使用仓库内 fixture，保持离线、结果确定。
- 导出 JSON 只输出数值，不标注字段来自官方还是 models.dev。
- models.dev 匹配范围：先在该提供商对应的 models.dev 提供商里找；找不到再到模型原厂（Anthropic、OpenAI、Google 等）条目里找。
- OpenAI、Google、xAI、智谱这几家按模型逐个抓取官方详情页。

## 参考

- 现有定价 JSON 规格：`specs/2026-05-06-model-pricing-json/`
