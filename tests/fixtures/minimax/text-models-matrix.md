---
agent:
  instructions: Use this search API to find relevant content across this site with keywords or natural-language queries, instead of crawling individual pages. Results are returned in Markdown.
  endpoint: https://platform.minimaxi.com/docs/.well-known/search?q={query}
  method: GET
  documentation: https://developers.cloudflare.com/ai-search/how-to/search-for-agents/
---

> ## Documentation Index
> Fetch the complete documentation index at: https://platform.minimaxi.com/docs/llms.txt
> Use this file to discover all available pages before exploring further.

# 模型对比

> 横向对比 MiniMax 开放平台官方模型与三方模型的支持接口、输入模态、上下文与输出上限、参数支持与思考控制。

## 基础能力

<table>
  <thead>
    <tr>
      <th>模型</th>
      <th>支持接口</th>
      <th>输入模态</th>
      <th>上下文 / 输出（默认 / 最大）</th>
      <th>思考与 `effort`</th>
    </tr>
  </thead>

  <tbody>
    <tr>
      <td>官方模型</td>

      <td colSpan="4" />
    </tr>

    <tr>
      <td>`MiniMax-M4`</td>
      <td>Messages\
      Chat Completions\
      Responses</td>
      <td>文本、图片、视频</td>
      <td>上下文 1M\
      默认 128K / 最大 256K</td>
      <td>强制开启（`adaptive`）\
      默认 `max`</td>
    </tr>

    <tr>
      <td>`MiniMax-M4-Highspeed`</td>
      <td>Messages\
      Chat Completions\
      Responses</td>
      <td>文本、图片、视频</td>
      <td>上下文 1M\
      默认 128K / 最大 256K</td>
      <td>强制开启（`adaptive`）\
      默认 `max`</td>
    </tr>

    <tr>
      <td>`MiniMax-Internal-Model`</td>
      <td>Messages\
      Responses</td>
      <td>文本、图片、视频</td>
      <td>上下文 1M\
      默认 128K / 最大 256K</td>
      <td>强制开启（摘要 + 加密回放）\
      默认 `max`</td>
    </tr>

    <tr>
      <td>`MiniMax-M3.1-Flash`</td>
      <td>Messages\
      Chat Completions\
      Responses</td>
      <td>文本、图片、视频</td>
      <td>上下文 1M\
      默认 128K / 最大 512K</td>
      <td>强制开启（`adaptive`）\
      默认 `max`</td>
    </tr>

    <tr>
      <td>`MiniMax-M3`</td>
      <td>Messages\
      Chat Completions\
      Responses</td>
      <td>文本、图片、视频</td>
      <td>上下文 1M\
      默认 128K / 最大 512K</td>
      <td>可开关\
      不支持深度调节</td>
    </tr>

    <tr>
      <td>三方模型</td>

      <td colSpan="4" />
    </tr>

    <tr>
      <td>`DeepSeek-Flash`</td>
      <td>Messages\
      Chat Completions\
      Responses</td>
      <td>文本、图片</td>
      <td>上下文 1M\
      默认 8K（关闭思考）/ 64K（开启思考）\
      默认 128K（`effort=max`）/ 最大 384K</td>
      <td>默认开启（可关闭）\
      默认 `high`</td>
    </tr>
  </tbody>
</table>

## 参数支持

<table>
  <thead>
    <tr>
      <th>模型</th>
      <th>`thinking`</th>
      <th>`output_config.effort`\
      `reasoning_effort`\
      `reasoning.effort`</th>
      <th>`temperature`</th>
      <th>`top_p`</th>
      <th>`service_tier`</th>
    </tr>
  </thead>

  <tbody>
    <tr>
      <td>官方模型</td>

      <td colSpan="5" />
    </tr>

    <tr>
      <td>
        `MiniMax-M4`\

        `MiniMax-M4-Highspeed`
      </td>

      <td>仅 `adaptive`\
      默认开启</td>
      <td>`low` / `medium` / `high` / `xhigh` / `max`\
      默认 `max`</td>
      <td>不支持（固定 `1`）</td>
      <td>不支持（固定 `0.95`）</td>
      <td>不支持</td>
    </tr>

    <tr>
      <td>`MiniMax-Internal-Model`</td>
      <td>仅 `adaptive`（默认开启）\
      `display` / `reasoning.summary`</td>
      <td>`low` / `medium` / `high` / `xhigh` / `max`\
      默认 `max`</td>
      <td>不支持（固定 `1`）</td>
      <td>不支持（固定 `0.95`）</td>
      <td>不支持</td>
    </tr>

    <tr>
      <td>`MiniMax-M3.1-Flash`</td>
      <td>仅 `adaptive`\
      默认开启</td>
      <td>`low` / `medium` / `high` / `xhigh` / `max`\
      默认 `max`</td>
      <td>不支持（固定 `1`）</td>
      <td>不支持（固定 `0.95`）</td>
      <td>不支持</td>
    </tr>

    <tr>
      <td>`MiniMax-M3`</td>
      <td>`adaptive` / `disabled`\
      省略：Messages / Responses 关\
      Chat Completions 开</td>
      <td>不支持深度调节\
      `none`：关闭思考</td>
      <td>不支持（固定 `1`）</td>
      <td>不支持（固定 `0.95`）</td>
      <td>`standard`\
      `priority`</td>
    </tr>

    <tr>
      <td>三方模型</td>

      <td colSpan="5" />
    </tr>

    <tr>
      <td>`DeepSeek-Flash`</td>
      <td>`enabled` / `adaptive` / `disabled`\
      默认开启</td>
      <td>`low` / `medium` / `high` / `xhigh` / `max`\
      默认 `high`\
      `none`：关闭思考</td>
      <td>关思考 `[0, 2]`（默认 `1`）\
      开思考固定 `1`</td>
      <td>开思考 `[0.95, 1]`（默认 `1`）\
      关思考固定 `1`</td>
      <td>不支持</td>
    </tr>
  </tbody>
</table>

定价详情（含 `DeepSeek-Flash` 峰谷时段价格及 `MiniMax-M3` 优先服务价格）请参阅[定价概览](https://platform.minimaxi.com/docs/pricing/overview.md#models/text)。
