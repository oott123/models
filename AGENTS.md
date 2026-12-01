# Repository Guidelines

## Project Structure & Module Organization

This Python package uses a `src/` layout. The CLI entry point is `src/models_pricing/cli.py`, shared logic is in `src/models_pricing/core/`, and provider integrations are in `src/models_pricing/plugins/`. Tests live in `tests/`; provider fixtures are under `tests/fixtures/<provider>/`. Specs live in `specs/`, and helper scripts live in `scripts/`.

## Build, Test, and Development Commands

- `uv sync`: install runtime and development dependencies from `pyproject.toml` and `uv.lock`.
- `uv run pytest`: run the full test suite.
- `uv run models-pricing list-providers --json`: list built-in providers in JSON form.
- `uv run models-pricing export --pretty`: export normalized pricing for all providers.
- `uv run models-pricing export --provider openai --output pricing.json --pretty`: export a selected provider to a file.
- `uv run models-pricing export --output dist/pricing.json --pretty`: refresh the committed distribution JSON after code or fixture changes.
- `bash scripts/download-fixtures.sh`: refresh provider pricing fixtures used by tests.

## Coding Style & Naming Conventions

Use modern Python with type-oriented, explicit code. Keep modules focused by responsibility: fetching and parsing helpers belong in `core/`, provider-specific logic belongs in `plugins/`, and CLI concerns belong in `cli.py`. Name provider modules after the provider id, for example `openai.py`. Plugin modules should expose a `Plugin` class with `provider_id`, `provider_name`, `homepage`, `sources`, `models_dev_providers`, `fetch()`, and `parse()`. `models_dev_providers` lists the models.dev provider ids used to fill limits and input modalities the provider does not publish.

Prefer snake_case for functions, variables, and modules. Keep formatting consistent: 4-space indentation, concise imports, and readable Pydantic model usage. Do not introduce browser automation dependencies; plugins should use public JSON, CSV, Markdown, HTML parsing, or stable regular expressions.

## Testing Guidelines

Tests use `pytest`, configured with `pythonpath = ["src"]`. Add tests under `tests/` using the `test_*.py` naming pattern. Keep default tests deterministic and offline by relying on fixtures in `tests/fixtures/`. When changing provider parsing, include fixture coverage and schema or normalization assertions where applicable.

After every code or fixture change, run `uv run models-pricing export --output dist/pricing.json --pretty` so the distribution JSON stays current with the implementation.

## Commit & Pull Request Guidelines

Recent commits use short, imperative summaries such as `Implement initial project structure and setup` and `Update project configuration and documentation for models-pricing`. Follow that style: start with a verb, keep the subject concise, and describe the repository area when helpful.

Pull requests should include a description of the change, any provider or schema impacts, and the test command used, typically `uv run pytest`. Link related issues or specs when available. For fixture updates, note the source pages refreshed and whether pricing behavior changed.

## Security & Configuration Tips

The CLI caches fetched documents under `.cache/models-pricing` by default. Do not commit generated cache contents, local virtual environments, or ad hoc export files unless they are intentional fixtures or documented artifacts.
