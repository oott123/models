# 设计

## 目标

在每个模型上增加两项思考数据：

- 允许的 effort 档位列表
- 默认 effort 档位

数据优先取自各提供商的官方文档或公开接口。官方没有给出档位列表的模型，从 models.dev 的 `reasoning` 和 `reasoning_options` 补齐。models.dev 没有默认档位，默认档位只来自官方。

## 数据模型

新增档位词表，按思考深度从低到高排列：

```
none, instant, minimal, low, medium, high, xhigh, max
```

- `none` 只在来源把它列为 effort 参数的取值时出现（例如 OpenAI `gpt-5.1`、xAI `grok-4.3`）。通过单独的开关关闭思考（Anthropic、DeepSeek、智谱的 `thinking.type: disabled`）不算 `none`。
- `instant` 目前只出现在 Vercel 的 `inception/mercury-3`（`instant, low, medium, high`），它比 `minimal` 更浅，排在 `none` 之后、`minimal` 之前。

`ModelPricing` 新增两个字段：

- `reasoning_efforts: list[ReasoningEffort] | None`
  - `None`：来源没有给出。
  - `[]`：来源明确说明该模型不能调节档位。
  - 非空列表：允许的档位，不能重复，按词表顺序排列。
- `default_reasoning_effort: ReasoningEffort | None`
  - 只有 `reasoning_efforts` 是非空列表时才能设置，且必须在列表里。
  - 来源没有给出默认值时为 `None`。

schema 版本从 `1.1` 升到 `1.2`。

档位只记录 effort 参数真正接受、会改变思考深度的取值。来源列出的“别名映射”（如 DeepSeek 把 `medium` 映射到 `high`）不计入。

## 解析辅助工具

`core/normalize.py` 新增：

- `parse_reasoning_efforts(values)`：把来源用词逐个校验为 `ReasoningEffort`，检查不重复，按词表顺序返回。遇到词表之外的值抛出 `ValueError`，插件以 `failed_parse` 失败。

来源里的档位都已经是小写英文词，因此不需要逐插件的映射表。

## 各提供商的官方数据

| 提供商 | 数据来源 | 档位 | 默认 |
|---|---|---|---|
| anthropic | 新增 `https://platform.claude.com/docs/en/build-with-claude/effort.md`；默认值取现有 `models/overview.md` | ✓ | ✓ |
| openai | 现有逐模型详情页 `models/<id>.md` 的正文句子 | ✓ | ✓ |
| google | 新增 `https://ai.google.dev/gemini-api/docs/thinking.md.txt` 的档位表 | ✓ | ✓ |
| xai | 现有逐模型详情页的 `Reasoning` 和 `Reasoning efforts` 两行 | ✓ | ✓ |
| kimi | 新增 `https://platform.kimi.com/docs/api/models-overview.md` 的参数对比表 | ✓ | ✓ |
| deepseek | 新增 `https://api-docs.deepseek.com/zh-cn/guides/thinking_mode` 的控制参数表 | ✓ | ✓ |
| minimax | 现有 `text-generation.md` 的“思考深度档位（effort）”一节 | ✓ | ✓ |
| stepfun | 新增 `https://platform.stepfun.com/docs/zh/guides/developer/reasoning.md` 的说明句 | ✓ | |
| zhipu | 现有逐模型详情页里的思考参数表 | ✓ | ✓ |
| vercel | 现有 `/v1/models` 的 `reasoning_options` | ✓ | |
| xiaomi、zenmux、orcarouter、siliconflow、cursor | 官方没有档位数据，全部由 models.dev 补齐 | | |

各家的解析规则：

- **anthropic**：
  - `effort.md` frontmatter 的 `supportedModels` 列表是支持 effort 的模型。列表项形如 `claude-opus-4-5-20251101` 时，去掉末尾的 `-YYYYMMDD` 再匹配。
  - 这些模型都支持 `low`、`medium`、`high`。
  - “Effort levels”表中 `max`、`xhigh` 两行的说明写成 `Available on <模型名>, <模型名>, ..., and <模型名>.`。按 `, ` 和 `and ` 拆出模型名，经 `normalize_model_id` 后得到支持该档位的模型。拆出的模型不在 `supportedModels` 里时抛出 `ValueError`。
  - 定价模型匹配上 `supportedModels` 的，得到上述档位；匹配不上的，记为 `[]`。
  - 默认档位取 `models/overview.md` 对比表的 “Default effort” 行（单元格形如 `` `high` ``）。该行只覆盖当前模型，其余模型默认值为 `None`。
- **openai**：
  - 在详情页正文（空白折叠成单个空格后）依次尝试以下句式，取第一个命中的：
    1. `reasoning.effort supports: <列表>.`，`reasoning.effort` 可带反引号、首字母可大写，冒号可省略（`gpt-5`、`gpt-5.1`、`gpt-6-sol` 等）；
    2. `supports reasoning.effort: <列表>.`（`gpt-5.2-pro`）；
    3. `supports <列表> reasoning effort settings`（`gpt-5.3-codex`）；
    4. ``defaults to (and only supports) `reasoning.effort: <档位>` ``（`gpt-5-pro`），档位同时是默认值；
    5. `reasoning effort (<列表>)`（`gpt-oss-120b`）。
  - `<列表>` 去掉反引号后按 `,` 和 `and` 拆分。每项是 `<档位>` 或 `<档位> (default)`，带 `(default)` 的是默认值。其他写法抛出 `ValueError`。
  - 没有命中任何句式的详情页（如 `gpt-6.2-astra`、`o3`、非思考模型）记为 `None`，交给 models.dev。
- **google**：
  - 解析 `thinking.md.txt` 中表头为 `Model | Default Thinking | Levels Supported` 的表。
  - 模型列是模型 id，经 `normalize_model_id` 与定价模型的 id 或别名匹配。
  - “Levels Supported”按 `, ` 拆分得到档位。
  - “Default Thinking”写成 `On (<档位>)` 时取括号里的档位作为默认值；写成 `Off` 时默认值为 `None`。其他写法抛出 `ValueError`。
  - 表里没有的模型记为 `None`。
- **xai**：
  - 详情页有 `**Reasoning efforts (supported):**` 行时，取其中反引号里的档位；`**Reasoning efforts (default):**` 行给出默认值。
  - 没有档位行、但有 `**Reasoning:** No` 时记为 `[]`。
  - 没有档位行、`**Reasoning:** Yes` 时记为 `None`（例如 `grok-4.20-multi-agent-0309` 的档位含义是代理数量，详情页没有列出）。
  - 没有详情页的模型记为 `None`。
- **kimi**：
  - 解析 `models-overview.md` 中表头首列为“参数”的对比表，取 `` `reasoning_effort` `` 行。
  - 表头的模型列有两种：
    - 反引号包住的模型 id，直接作为该列的模型；
    - 其他列名（如“K3 系列”）通过表格上方的句子 ``下表的 <列名> 一列适用于 `<id>`、`<id>` 和 `<id>`。`` 得到模型列表。
  - 句子 ``` `<id A>` 与 `<id B>` 的参数约束相同。``` 表示模型 A 沿用模型 B 所在列。
  - 无法确定模型的列抛出 `ValueError`。
  - 单元格写法：
    - `` `"low"` / `"high"` / `"max"`（默认 `"max"`） `` 解析为档位列表和默认值；
    - `不支持` 记为 `[]`；
    - 其他写法抛出 `ValueError`。
- **deepseek**：
  - 文档是 HTML。在“思考模式开关与思考强度控制”表中，取“思考强度控制”行的“控制参数（OpenAI 格式）”单元格，形如 `{"reasoning_effort": "low/high/max"}`，按 `/` 拆分得到档位。
  - 默认值取表格下方说明里的 `effort 默认为 <档位>`。
  - 文档说明对所有 DeepSeek 模型适用，因此档位和默认值写入定价页的每个模型。
- **minimax**：
  - 在 `### 思考深度档位（effort）` 一节内：
    - 档位取 `` `effort` 可取 `low`、`medium`、... `` 句子里反引号中的值；
    - ``` `<模型名>` 省略 `effort` 时默认为 `<档位>` ``` 句子给出适用的模型和默认值。
  - 该句子点名的模型得到档位和默认值，其他模型记为 `None`。
- **stepfun**：
  - 在 `reasoning.md` 中找到含“控制思考深度”的段落，按 `；` 和 `。` 切成分句。
  - 形如 ``<模型名> 与 <模型名> 支持 `low`、`medium`、`high` `` 的分句给出档位：模型名按 ` 与 ` 拆分，经 `normalize_model_id` 后与定价模型匹配。
  - 没有点名的模型记为 `None`。
- **zhipu**：
  - 详情页中表头为 `Parameter | Values | Default | Description` 的表，取 `` `reasoning_effort` `` 行：
    - Values 列形如 `` `low`, `high`, `max` ``，得到档位；
    - Default 列得到默认值。
  - 这组数据适用于模型总览页中链接到该详情页的所有模型。
  - 没有这张表的详情页，对应模型记为 `None`。
- **vercel**：
  - `reasoning_options` 为 `null` 时记为 `None`。
  - 为列表时，取 `type` 为 `effort` 的那一项的 `values`；没有 `effort` 项时记为 `[]`。
  - `type` 只允许 `effort`、`toggle`、`budget_tokens`，其他值抛出 `ValueError`。
  - 接口没有默认档位。

## models.dev 补全

### 解析

- `_Model` 增加两个字段：
  - `reasoning: bool | None`
  - `reasoning_options: list[_ReasoningOption] | None`，`_ReasoningOption` 包含 `type` 和可选的 `values`。
- `ModelsDevEntry` 增加 `reasoning_efforts`，取值规则：
  - `reasoning` 为 `false`：`[]`；
  - `reasoning` 为 `true` 且 `reasoning_options` 是列表：取 `effort` 项的 `values`；没有 `effort` 项时为 `[]`；
  - 其余情况：`None`。
- `type` 的校验与 Vercel 相同。

### 只解析用到的提供商

完整的 `api.json` 里有本项目用不到的提供商使用词表之外的档位（例如 groq 的 `default`）。如果对整个文件严格校验，models.dev 会整体加载失败。

因此 `ModelsDevCatalog.from_document` 改为接收需要的提供商 id 集合，只校验和索引这些提供商，其余提供商不解析。需要的集合是本次运行所选插件的 `models_dev_providers` 加上原厂集合 `ORIGIN_PROVIDERS`；查找时只会用到这些提供商。

集合中的提供商在 `api.json` 里不存在时抛出 `ValueError`，models.dev 以 `failed_parse` 失败。

### 合并

- `reasoning_efforts`：插件给出的值为 `None` 时，用匹配到的 models.dev 条目的值填写；插件给出的 `[]` 或非空列表保留。
- `default_reasoning_effort`：只来自插件，不做合并。

## 导出

`_model_payload` 在 `input_modalities` 之后输出 `reasoning_efforts` 和 `default_reasoning_effort`。两个键总是存在，没有数据时为 `null`。

## 测试

- schema 测试：
  - `reasoning_efforts` 拒绝重复、乱序和未知值，接受 `[]`；
  - `default_reasoning_effort` 在列表为 `None` 或 `[]` 时被拒绝，不在列表中时被拒绝。
- `parse_reasoning_efforts` 的排序和非法值。
- 每个有官方数据的插件用 fixture 断言档位和默认值，并覆盖各自的特殊情况：
  - Anthropic：一个只支持 `max` 不支持 `xhigh` 的模型（Opus 4.6），一个不在 `supportedModels` 中的模型记为 `[]`（Haiku 4.5）；
  - OpenAI：五种句式中的至少三种，以及没有句式的页面记为 `None`；
  - Google：`On (<档位>)` 和 `Off` 两种默认值；
  - xAI：有档位行、`Reasoning: Yes` 无档位行两种情况；
  - Kimi：“K3 系列”列、`不支持`、“参数约束相同”句子；
  - Vercel：`null`、只有 `toggle`、含 `instant` 三种情况。
- models.dev 测试：
  - `reasoning: false` 记为 `[]`；
  - 只有 `toggle` / `budget_tokens` 记为 `[]`；
  - 插件给出 `[]` 时不被覆盖；
  - 未知档位报错；
  - 提供商集合之外的数据不参与校验；
  - 集合中的提供商缺失时报错。
- CLI 测试：导出 JSON 中出现 models.dev 补全的档位，两个新键总是存在。
