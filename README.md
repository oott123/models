# Models Pricing

Fetch model pricing from provider public pages and export a normalized JSON dataset.

The first implementation includes built-in plugins for:

- `openai`
- `anthropic`

The project intentionally avoids Playwright, Selenium, Puppeteer, and other headless browser dependencies. Plugins should use public JSON/CSV/Markdown, HTML parsing, or stable regular expressions. Unknown or unpublished prices are exported as `null`; `0` is only for prices that are explicitly free.

## Install

```bash
uv sync
```

## CLI

List providers:

```bash
uv run models-pricing list-providers --json
```

Export all providers:

```bash
uv run models-pricing export --pretty
```

Export selected providers to a file:

```bash
uv run models-pricing export --provider openai --provider anthropic --output pricing.json --pretty
```

Options:

- `--provider <id>` can be repeated.
- `--all` runs all built-in providers. This is also the default when no provider is given.
- `--cache-dir <path>` defaults to `.cache/models-pricing`.
- `--cache-ttl <seconds>` defaults to `86400`.
- `--no-cache` refreshes requests and skips cache reads.
- `--strict` exits non-zero if any plugin fails.
- `--pretty` formats JSON with indentation.

## JSON Shape

The export has a stable top-level shape:

```json
{
  "schema_version": "1.2",
  "providers": []
}
```

Each provider contains `id`, `name`, and `models`. Each model contains `id`,
`name`, `aliases`, `currency`, `unit`, `prices`, `limits`,
`input_modalities`, `reasoning_efforts`, and `default_reasoning_effort`. Each price is either a flat
price with `type` and `price`, or a tiered price with `type`, `basis`, and
`tiers`; each tier keeps `min_input_tokens` and `price`.

Each model includes up to six price fields:

- `input`
- `output`
- `cache_read`
- `cache_write`
- `cache_write_long`
- `implicit_cache_read`

Empty price fields are omitted. All token prices are normalized to
`per_1m_tokens`. Provider native currency is preserved, currently as ISO 4217
currency codes such as `USD`.

`limits` holds `context_tokens`, `max_input_tokens`, and `max_output_tokens`;
limits the source does not publish are omitted. `max_input_tokens` is only set
when a source states it separately from the context window. `input_modalities`
lists the accepted inputs in the order `text`, `image`, `video`, `audio`, `pdf`,
or is `null` when unknown.

`reasoning_efforts` lists the accepted thinking effort levels in the order
`none`, `instant`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`. It is
`null` when unknown and `[]` when the source states the effort is not
adjustable. `default_reasoning_effort` is the level used when a request omits
the effort, or `null` when the provider does not publish it.

Limits, input modalities, and effort levels come from provider pages first.
Fields a provider does not publish are filled from
[models.dev](https://models.dev); the export does not mark which source a value
came from. Default effort levels only come from provider pages.

## Development

Run tests:

```bash
uv run pytest
```

Built-in plugins live under `src/models_pricing/plugins`. A plugin exposes a `Plugin` class with:

- `provider_id`
- `provider_name`
- `homepage`
- `sources`
- `models_dev_providers`
- `fetch(context)`
- `parse(documents, context)`

Default tests use local fixtures and do not access the network.

Refresh pricing fixtures from provider pages:

```bash
bash scripts/download-fixtures.sh
```

OpenAI is downloaded from `https://developers.openai.com/api/docs/pricing.md`, which exposes the pricing page source in a machine-readable Markdown/MDX form. Anthropic is downloaded from `https://platform.claude.com/docs/en/about-claude/pricing.md`. Google is downloaded from `https://ai.google.dev/gemini-api/docs/pricing.md.txt`: the Gemini pricing page is served by Google AI Studio, whose HTML shell carries no pricing tables, so its Markdown export is authoritative. Zhipu is downloaded from `https://docs.bigmodel.cn/cn/guide/start/pricing.md`; the pricing site page loads the same data through an authenticated API.
