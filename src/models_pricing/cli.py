from __future__ import annotations

import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from models_pricing.core.export import build_export, run_plugin, write_export
from models_pricing.core.fetch import FetchClient
from models_pricing.core.models_dev import ModelsDevStatus, catalog_provider_ids, enrich_provider, load_models_dev
from models_pricing.core.plugin import PluginContext, PluginStatus, select_plugins

app = typer.Typer(no_args_is_help=True)


@app.command("list-providers")
def list_providers(
    json_output: Annotated[bool, typer.Option("--json", help="Output provider list as JSON.")] = False,
) -> None:
    plugins = select_plugins()
    payload = [
        {
            "id": plugin.provider_id,
            "name": plugin.provider_name,
            "homepage": plugin.homepage,
            "sources": [source.model_dump(mode="json") for source in plugin.sources],
        }
        for plugin in plugins
    ]
    if json_output:
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    for plugin in payload:
        typer.echo(f"{plugin['id']}\t{plugin['name']}")


@app.command("export")
def export(
    providers: Annotated[
        list[str] | None,
        typer.Option("--provider", help="Provider id to export. Can be repeated."),
    ] = None,
    all_providers: Annotated[bool, typer.Option("--all", help="Run all providers.")] = False,
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Output JSON path.")] = None,
    cache_dir: Annotated[
        Path,
        typer.Option("--cache-dir", help="HTTP cache directory."),
    ] = Path(".cache/models-pricing"),
    cache_ttl: Annotated[int, typer.Option("--cache-ttl", help="HTTP cache TTL in seconds.")] = 86400,
    no_cache: Annotated[bool, typer.Option("--no-cache", help="Refresh requests and skip cache reads.")] = False,
    strict: Annotated[bool, typer.Option("--strict", help="Fail on any plugin error.")] = False,
    pretty: Annotated[bool, typer.Option("--pretty", help="Pretty-print JSON.")] = False,
) -> None:
    selected = select_plugins(None if all_providers or not providers else providers)
    retrieved_at = datetime.now(UTC)
    fetch = FetchClient(cache_dir=cache_dir, cache_ttl=cache_ttl, no_cache=no_cache)
    context = PluginContext(fetch=fetch, retrieved_at=retrieved_at, cache_dir=cache_dir, strict=strict)

    results = [run_plugin(plugin, context) for plugin in selected]
    for result in results:
        if result.status is PluginStatus.SUCCESS:
            typer.echo(f"{result.provider_id}: success", err=True)
        else:
            typer.echo(f"{result.provider_id}: {result.status.value}: {result.error}", err=True)

    models_dev = load_models_dev(context, catalog_provider_ids(selected))
    if models_dev.status is ModelsDevStatus.SUCCESS:
        typer.echo("models-dev: success", err=True)
    else:
        typer.echo(f"models-dev: {models_dev.status.value}: {models_dev.error}", err=True)

    if strict and (
        any(result.status is not PluginStatus.SUCCESS for result in results)
        or models_dev.status is not ModelsDevStatus.SUCCESS
    ):
        raise typer.Exit(code=1)

    if models_dev.catalog is not None:
        plugins_by_id = {plugin.provider_id: plugin for plugin in selected}
        results = [
            replace(
                result,
                pricing=enrich_provider(
                    result.pricing,
                    models_dev.catalog,
                    plugins_by_id[result.provider_id].models_dev_providers,
                ),
            )
            if result.pricing is not None
            else result
            for result in results
        ]

    pricing_export = build_export(results, generated_at=retrieved_at)
    content = write_export(pricing_export, output, pretty=pretty)
    if content is not None:
        sys.stdout.write(content)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
