# 设计

## 目标

在每个模型上增加四项能力数据：

- 上下文窗口 tokens
- 最大输入 tokens
- 最大输出 tokens
- 输入模态（文本、图片、视频、音频、PDF）

数据优先取自各提供商的官方页面或公开接口。官方没有给出的字段，从 models.dev 的 `https://models.dev/api.json`（MIT 许可）补齐。导出 JSON 只输出数值，不标注字段来源。

同时修复 Anthropic 插件把表格里的链接注释拼进模型 id 的问题。

## 数据模型

`ModelPricing` 新增两个字段：

- `limits: ModelLimits`：包含 `context_tokens`、`max_input_tokens`、`max_output_tokens` 三项，每项是正整数或 `None`。`None` 表示来源没有给出。
- `input_modalities: list[Modality] | None`：`Modality` 取值为 `text`、`image`、`video`、`audio`、`pdf`。列表必须非空、不能重复，并按这个顺序排列。`None` 表示来源没有给出。

语义约定：

- `max_input_tokens` 只在来源单独给出最大输入时填写，不从上下文推导。目前只有 OpenAI 详情页、Google 旧版详情页和部分 models.dev 条目会给出。
- `max_output_tokens` 取普通同步请求的上限。Google 的长输出模式（long decode）上限、Cursor 的 Max Mode 上下文这类需要额外开关的数值不采用。
- `input_modalities` 表示该平台接受的完整输入模态列表。来源只说明“是否支持图片”时，只有当该平台的输入面只有文本和图片两种（DeepSeek），插件才填写这一项。

schema 版本从 `1.0` 升到 `1.1`。

现在散落在 `metadata` 里的同类信息改为写入新字段，并从 `metadata` 删除。涉及的 key 有：

- `context_window_tokens`（kimi、cursor、xai、zenmux；cursor 页面改版后不再提供这项数据）
- `context_window`、`max_tokens`（vercel）
- `context_length`、`max_completion_tokens`、`input_modalities`、`output_modalities`、`context_window`、`max_output`（orcarouter）

## 解析辅助工具

`core/normalize.py` 新增以下函数：

- `parse_token_count(text)`：把 `1,048,576`、`200K`、`200k`、`1M`、`1.5M`、`384K tokens` 这类写法解析成整数。`K` 按 1,000 计，`M` 按 1,000,000 计，不当作 1024 的倍数。无法解析时抛出 `ValueError`。xAI 插件里原有的 token 数解析函数改为调用它。
- `modality_list(values)`：把已经映射成 `Modality` 的值去重，并按规定顺序排序。
- `map_modalities(values, vocabulary)`：按插件传入的映射表把来源用词转换为 `Modality`，再交给 `modality_list` 处理。
- `optional_token_count(value)`：用于 JSON 接口的数值字段，`null` 和 0 记为 `None`，正整数原样返回，其他值抛出 `ValueError`。

各插件维护自己的“来源用词 → `Modality`”映射表。遇到映射表之外的用词就抛出 `ValueError`，插件以 `failed_parse` 失败，不静默丢弃。来源里的“文件”统一映射为 `pdf`：包括 ZenMux 和 OrcaRouter 的 `file`，以及智谱的“文件”。

## 抓取层

- `RawDocument.url` 记录请求时的 URL，不记录重定向后的 URL，缓存读出的文档也一样。插件按自己声明的 URL 识别文档，而部分提供商会把文档跳转到别的域名（例如 MiniMax 跳到 `platform.minimax.cn`，Google 跳到 `aistudio.google.com`）。
- `FetchError` 新增 `status_code`。HTTP 错误时为响应状态码，网络错误时为 `None`，供插件区分“页面不存在”和其他失败。
- 插件的 `parse` 在缺少补充文档（模型列表接口、模型总览页）时，只输出定价数据、不填写能力字段。`fetch` 总是同时返回这些文档，这个行为只用于只传定价页的测试。

## 各提供商的官方数据

| 提供商 | 数据来源 | 上下文 | 最大输入 | 最大输出 | 输入模态 |
|---|---|---|---|---|---|
| vercel | 现有 `/v1/models`：`context_window`、`max_tokens`、`modalities.input` | ✓ | | ✓ | ✓ |
| zenmux | 现有 `listByFilter`：`context_length`、`max_completion_tokens`、`input_modalities`（逗号分隔） | ✓ | | ✓ | ✓ |
| orcarouter | 现有价格列表：`context_length`、`max_completion_tokens`、`input_modalities`。有详情接口文档时，详情的 `context_window`、`max_output` 覆盖列表值 | ✓ | | ✓ | ✓ |
| cursor | 现有定价页已改为服务端渲染的 HTML 表格，不再提供上下文和图片支持；全部由 models.dev 按原厂补齐 | | | | |
| deepseek | 现有定价页：“上下文长度”“输出长度”“图像理解”三行 | ✓ | | ✓ | ✓ |
| kimi | 现有定价页里已经在解析的上下文窗口 | ✓ | | | |
| xiaomi | 新增 `https://platform.xiaomimimo.com/api/v1/models`：`context_length`、`max_output_length`、`architecture.input_modalities` | ✓ | | ✓ | ✓ |
| siliconflow | 现有定价页内嵌的 Next.js 数据中的 `"models":[...]` 数组：`contextLen` | ✓ | | | |
| minimax | 新增 `https://platform.minimaxi.com/docs/guides/text-generation.md` 表格（模型名称 / 上下文窗口） | ✓ | | | |
| anthropic | 新增 `https://platform.claude.com/docs/en/about-claude/models/overview.md` 的两张表 | ✓ | | ✓ | |
| openai | 新增索引 `https://developers.openai.com/api/docs/models/all.md`，以及索引列出的每个 `models/<id>.md` | ✓ | ✓ | ✓ | ✓ |
| google | 新增索引 `https://ai.google.dev/gemini-api/docs/models.md.txt`，以及索引链接的每个 `models/<slug>.md.txt` | ✓ | ✓ | ✓ | ✓ |
| xai | 新增 Text API 定价表里每个模型的 `https://docs.x.ai/developers/models/<id>.md` | ✓ | | | ✓ |
| zhipu | 新增索引 `https://docs.bigmodel.cn/cn/guide/start/model-overview.md`，以及它链接的 `guide/models/{text,vlm,free}/<slug>.md` | ✓ | | ✓ | ✓ |
| stepfun | 不抓官方数据，全部由 models.dev 补齐 | | | | |

各家的解析规则：

- **openai**：
  - 从索引中提取 `/api/docs/models/<id>.md` 链接，逐个抓取。
  - 解析详情页 `## Model details` 列表里的这几行：`Input modalities: ...`、`N context window`、`Maximum input tokens: N`、`N max output tokens`。
  - 用 `normalize_model_id(<id>)` 与定价模型的 id 或别名匹配。
  - 索引里没有的定价模型（例如带日期的快照）不填写官方能力数据。
- **google**：
  - 从索引中提取相对链接 `/docs/models/<slug>`，抓取 `https://ai.google.dev/gemini-api/docs/models/<slug>.md.txt`。
  - 详情页每个 `## <model code>` 小节是一张属性表，只解析能匹配上定价模型的小节：
    - “Model code”给出模型 id。
    - `**Inputs**` 给出输入模态：先去掉括号里的限定说明（如 “Audio (up to 1 hour)”），再按 `,` 和 `and` 拆分、转小写。映射表为 text、image、images、video、audio、pdf，以及 Genie 世界模型的 “16:9 reference image”→image；Genie 的 “keyboard”“camera controls” 是控制输入，不算模态，直接排除。
    - 新版页面写 `**Context window (unified input and output token limit)** N` → 上下文；`**Max output** N ...` → 最大输出，取第一个数字。
    - 旧版页面写 `**Input token limit** N` → 最大输入；`**Output token limit** N` → 最大输出。旧版页面没有上下文，由 models.dev 补齐。
    - token 上限写成 0 时记为 `None`。
- **xai**：
  - 抓取定价表里每个文本模型的详情页。
  - `**Modalities:** text, image → text` 取箭头左侧作为输入模态。
  - `**Context window:** 500,000 tokens` 作为上下文；定价表的 Context 列不再使用。
  - 定价表里有的模型没有详情页（如 `grok-build-0.1`），详情页返回 404 时该模型不填写官方能力数据；其他抓取失败时，插件以 `failed_fetch` 失败。
- **zhipu**：
  - 索引表每行对应一个模型，给出“上下文”和“最大输出”，作为这两项的首选来源。
    - “上下文”单元格以 `输入：` 开头（如 GLM-OCR 的文件大小说明）、为空或为 `-` 时记为 `None`，其余值严格解析。
  - 索引表里的模型链接只取 `text`、`vlm`、`free` 三类，逐个抓取对应的 `.md` 页面。一个详情页往往覆盖整个系列，按 `[tab] <模型名>` 分出各模型的卡片。
    - 索引表没有的模型，上下文和最大输出取该模型自己 tab 下的 `[card] 上下文窗口`、`[card] 最大输出 Tokens`。
    - 输入模态先取该模型自己 tab 下的 `[card] 输入模态`；没有时取所链接页面的顶层卡片。
  - 输入模态的映射：文本→text，图片/图像→image，视频→video，音频→audio，文件/PDF→pdf。GLM-OCR 的卡片写成列表项 `* PDF、图片（JPG、PNG）`，解析时去掉开头的 `* ` 和全角括号里的格式说明。
- **anthropic**：
  - 第一张是对比表：首列是行标签，各列是模型。取“Context window”“Max output”两行。
  - 第二张是旧模型表：列名为 `Capabilities: Context window`、`Capabilities: Max output`。
  - 两张表都按 `normalize_model_id(清理后的模型名)` 与定价模型匹配。
  - 输入模态在官方文档里只有正文描述，因此不填写，交给 models.dev。
- **deepseek**：
  - 定价表“上下文长度”和“输出长度”两行是跨所有模型列的合并单元格，值适用于每个模型。
  - “输出长度”取“最大”后面的数值。
  - “图像理解”行的“支持 / 不支持”对应 `["text", "image"]` / `["text"]`。
- **cursor**：
  - 定价页改版后，模型数据不再放在 JS chunk 的数组里，而是直接渲染为 “Included models”“Model pricing”“Older models” 三张 HTML 表格。插件改为解析这些表格，模型 id 由显示名称经 `normalize_model_id` 得到（如 `Claude Opus 4.7 (fast mode)` → `claude-opus-4-7-fast-mode`）。
  - 页面不再提供上下文、图片支持等能力数据，插件不填写能力字段。
- **siliconflow**：
  - 把页面里所有 `self.__next_f.push([1, "..."])` 片段的字符串解码后拼接，定位 `"models":[` 数组并按 JSON 解析。
  - 按 `modelName` 经 `normalize_model_id` 后与定价模型匹配。
  - `contextLen` 为 0 表示站点没有给出，记为 `None`。
- **xiaomi**：
  - 接口里的 id 形如 `xiaomi/mimo-v2.6-pro`，去掉 `xiaomi/` 前缀后经 `normalize_model_id` 与定价模型匹配。
  - 输入模态取 `architecture.input_modalities`，不使用 `architecture.modality`。
- **vercel / zenmux / orcarouter**：字段值为 0 表示没有给出，记为 `None`。

## models.dev 补全

新模块 `core/models_dev.py` 负责抓取、解析和合并 models.dev 数据。

### 加载

- 用 `FetchClient.get_text("https://models.dev/api.json", cache_key="models-dev-api")` 抓取。
- 用 Pydantic 模型解析需要的子集：
  - 提供商 → `models` → `id`；
  - `limit.context`、`limit.input`、`limit.output`；
  - `modalities.input`。
- 没用到的字段忽略。
- `limit` 里值为 0 或缺失的项视为没有给出。
- `modalities.input` 出现五种 `Modality` 以外的值时，抛出 `ValueError`。
- 每个 models.dev 提供商内部，以 `normalize_model_id(model.id)` 为键建立索引。

### 匹配

每个插件新增类属性 `models_dev_providers: tuple[str, ...]`，声明自己对应的 models.dev 提供商 id：

| 插件 | `models_dev_providers` |
|---|---|
| openai | `("openai",)` |
| anthropic | `("anthropic",)` |
| google | `("google",)` |
| xai | `("xai",)` |
| deepseek | `("deepseek",)` |
| kimi | `("moonshotai-cn", "moonshotai")` |
| minimax | `("minimax-cn", "minimax")` |
| zhipu | `("zhipuai",)` |
| stepfun | `("stepfun",)` |
| xiaomi | `("xiaomi",)` |
| siliconflow | `("siliconflow-cn",)` |
| vercel | `("vercel",)` |
| zenmux | `("zenmux",)` |
| orcarouter | `("orcarouter",)` |
| cursor | `()` |

对每个模型，候选键是 `normalize_model_id` 处理后的模型 id 和全部别名。按以下顺序查找，命中即停：

1. **同提供商**：按 `models_dev_providers` 的顺序，在每个提供商的索引里查候选键。
2. **按厂商前缀查原厂**：如果候选键以厂商前缀表里的某个前缀加 `-` 开头，就去掉前缀，到该厂商对应的 models.dev 提供商里查剩下的部分。前缀按最长优先匹配。
3. **在原厂集合里查**：在原厂集合的所有提供商中查候选键。恰好一个提供商命中时采用；多个提供商命中时视为不匹配。

厂商前缀表（`normalize_model_id` 之后的形式 → models.dev 提供商）：

| 前缀 | 提供商 |
|---|---|
| `anthropic` | anthropic |
| `openai` | openai |
| `google` | google |
| `x-ai`、`xai` | xai |
| `deepseek`、`deepseek-ai` | deepseek |
| `moonshotai` | moonshotai |
| `minimax` | minimax |
| `z-ai`、`zai`、`zai-org`、`thudm` | zhipuai |
| `xiaomi` | xiaomi |
| `stepfun`、`stepfun-ai` | stepfun |
| `qwen`、`alibaba` | alibaba |
| `mistralai`、`mistral` | mistral |

原厂集合是上表右侧出现的全部提供商。

### 合并

- 逐个字段合并：`context_tokens`、`max_input_tokens`、`max_output_tokens`、`input_modalities` 四项。
- 插件给出的值保留；为 `None` 的字段用匹配到的 models.dev 条目的值填写。
- 合并结果重新构造 `ModelPricing`，经过同样的 schema 校验。

### 运行流程与错误处理

CLI 的 `export` 流程：

1. 运行所选插件。
2. 加载 models.dev。
3. 对每个成功插件的 `ProviderPricing` 执行补全。
4. 构建并写出导出结果。

models.dev 的抓取或解析失败时：

- stderr 输出 `models-dev: failed_fetch: ...` 或 `models-dev: failed_parse: ...`，导出继续进行，只是不补全。
- 传入 `--strict` 时，与插件失败一样，以非零状态退出。

## Anthropic 模型名修复

定价表的模型名单元格带有链接注释，例如：

- `Claude Opus 4.1 ([retired, except on ...](...))`
- `Claude Mythos 5 ([limited availability](...))`

`_clean_model_name` 改为删除所有“空白 + `([文字](链接))`”形式的注释，不再只删除 `deprecated`。清理后得到的模型 id 是 `claude-opus-4-1`、`claude-mythos-5`。

`metadata.source_model_name` 继续保留原始单元格文本。`deprecated` 标记仍按原始文本判断。

## 测试

- schema 测试覆盖以下情况：
  - `ModelLimits` 拒绝 0 和负数；
  - `input_modalities` 拒绝空列表、重复值、乱序和未知值；
  - 导出 JSON 的字段形状。
- 每个插件新增或更新 fixture，断言至少一个模型的四项数据，并覆盖各自的特殊情况：
  - OpenAI：带日期的快照没有官方数据；
  - Google：新旧两种标签格式；
  - SiliconFlow：`contextLen` 为 0；
  - Cursor：`contextWindow` 为 `"-"`。
- models.dev 测试使用从真实 `api.json` 裁剪出的 fixture，只保留 `models_dev_providers` 和原厂集合用到的提供商。覆盖以下情况：
  - 三种匹配路径；
  - 多个提供商命中时不匹配；
  - 只补空字段，不覆盖官方值；
  - 0 值记为没有给出；
  - 未知模态值报错。
- CLI 测试对 models.dev 加载打桩，不访问网络。
