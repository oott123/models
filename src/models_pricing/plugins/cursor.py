from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from models_pricing.core.fetch import FetchError, RawDocument
from models_pricing.core.normalize import normalize_model_id, parse_token_count
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import FlatPrice, ModelLimits, ModelPricing, PriceSet, PricingSource, ProviderPricing

PRICING_URL = "https://cursor.com/docs/models-and-pricing"

# The docs page renders its pricing tables from a model array embedded in one of
# the site JavaScript chunks; the Markdown export mirrors the same data but omits
# the first-party models (Composer, Grok). cursor.com serves Markdown instead of
# HTML to non-browser user agents, so this plugin fetches the page with a
# browser-like Accept header (without text/plain) to reach the HTML page.
_FETCH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
# The minifier renames the export that carries the array, so it is located by the
# shape of its first entry instead of by name.
_MODELS_ARRAY_PATTERN = re.compile(r'\[\{id:"[^"]+",slug:"[^"]+",')
_CHUNK_SRC_PATTERN = re.compile(r'src="(?P<src>/[^"?]+\.js)(?:\?[^"]*)?"')
_UNQUOTED_KEY_PATTERN = re.compile(r"(?P<prefix>[{,])(?P<key>[A-Za-z_$][\w$]*):")


class Plugin:
    provider_id = "cursor"
    provider_name = "Cursor"
    homepage = "https://cursor.com"
    models_dev_providers: tuple[str, ...] = ()
    sources = [
        PricingSource(url=PRICING_URL, description="Cursor models and pricing documentation"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        headers = _FETCH_HEADERS
        page = context.fetch.get_text(PRICING_URL, headers=headers, cache_key="cursor-models-and-pricing")
        documents = [page]
        for chunk_url in _chunk_urls(page.content):
            chunk = context.fetch.get_text(
                chunk_url,
                headers=headers,
                cache_key=f"cursor-chunk-{chunk_url.rsplit('/', 1)[-1]}",
            )
            if _MODELS_ARRAY_PATTERN.search(chunk.content):
                documents.append(chunk)
                return documents
        raise FetchError("could not find Cursor pricing data chunk")

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = next(
            (doc for doc in documents if _MODELS_ARRAY_PATTERN.search(doc.content)),
            None,
        )
        if document is None:
            raise ValueError("expected a document containing the Cursor MODELS array")
        entries = _parse_models_array(document.content)

        models: list[ModelPricing] = []
        for entry in entries:
            model = _model_from_entry(entry, document)
            if model is not None:
                models.append(model)
            models.extend(_models_from_sub_rows(entry, document))

        return ProviderPricing(
            id=self.provider_id,
            name=self.provider_name,
            homepage=self.homepage,
            sources=[
                PricingSource(
                    url=source.url,
                    description=source.description,
                    retrieved_at=documents[0].retrieved_at,
                )
                for source in self.sources
            ],
            models=models,
        )


def _chunk_urls(content: str) -> list[str]:
    urls: list[str] = []
    for match in _CHUNK_SRC_PATTERN.finditer(content):
        src = match.group("src")
        url = f"https://cursor.com{src}"
        if url not in urls:
            urls.append(url)
    return urls


def _parse_models_array(content: str) -> list[dict[str, Any]]:
    match = _MODELS_ARRAY_PATTERN.search(content)
    if match is None:
        raise ValueError("could not find the Cursor models array")
    array_start = match.start()
    array_end = _match_bracket(content, array_start)
    literal = content[array_start : array_end + 1]

    # The chunk stores plain data with JavaScript literal syntax: unquoted keys
    # and minified booleans (`!0` / `!1`).
    json_text = literal.replace("!0", "true").replace("!1", "false")
    json_text = _UNQUOTED_KEY_PATTERN.sub(lambda match: f'{match.group("prefix")}"{match.group("key")}":', json_text)
    # Minified decimals drop the leading zero (`.3`).
    json_text = re.sub(r"([:\[,])(-?)\.(\d)", r"\g<1>\g<2>0.\g<3>", json_text)
    parsed = json.loads(json_text)
    if not isinstance(parsed, list):
        raise ValueError("expected Cursor MODELS to be an array")
    return parsed


def _match_bracket(content: str, start: int) -> int:
    depth = 0
    in_string: str | None = None
    escaped = False
    for index in range(start, len(content)):
        char = content[index]
        if escaped:
            escaped = False
            continue
        if in_string is not None:
            if char == "\\":
                escaped = True
            elif char == in_string:
                in_string = None
            continue
        if char in "\"'`":
            in_string = char
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return index
    raise ValueError("unbalanced Cursor MODELS array")


def _model_from_entry(entry: dict[str, Any], document: RawDocument) -> ModelPricing | None:
    prices = PriceSet(
        input=_price(entry.get("uncachedInput"), document, "Input"),
        output=_price(entry.get("output"), document, "Output"),
        cache_read=_price(entry.get("cacheRead"), document, "Cache Read"),
        cache_write=_price(entry.get("cacheWrite"), document, "Cache Write"),
        cache_write_long=None,
        implicit_cache_read=None,
    )
    if prices.input is None and prices.output is None:
        return None

    name = entry["name"]
    metadata: dict[str, object] = {
        "source_model_name": name,
        "source_provider": entry.get("provider", ""),
        "hidden": bool(entry.get("hidden", False)),
    }
    if entry.get("link"):
        metadata["link"] = entry["link"]
    if entry.get("notes"):
        metadata["notes"] = entry["notes"]
    context_window = entry.get("contextWindow")

    return ModelPricing(
        id=normalize_model_id(entry["id"]),
        name=name,
        aliases=[],
        currency="USD",
        prices=prices,
        # "-" marks models whose context window Cursor does not publish.
        limits=ModelLimits(
            context_tokens=None if context_window in {None, "-"} else parse_token_count(context_window),
        ),
        # Cursor only accepts text and image attachments, so the image flag
        # describes the complete input surface.
        input_modalities=["text", "image"] if entry.get("supportsImage") else ["text"],
        metadata=metadata,
    )


def _models_from_sub_rows(entry: dict[str, Any], document: RawDocument) -> list[ModelPricing]:
    models: list[ModelPricing] = []
    for sub_row in entry.get("subRows") or []:
        if "uncachedInput" not in sub_row and "output" not in sub_row:
            continue
        name = sub_row.get("displayName") or f'{entry["name"]} ({sub_row["name"]})'
        combined = {
            **entry,
            **sub_row,
            "name": name,
            "hidden": entry.get("hidden", False),
        }
        combined.pop("subRows", None)
        model = _model_from_entry(combined, document)
        if model is not None:
            models.append(model)
    return models


def _price(value: object, document: RawDocument, label: str) -> FlatPrice | None:
    if value is None:
        return None
    amount = Decimal(str(value))
    return FlatPrice(
        price=amount,
        source_url=PRICING_URL,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: ${amount} / 1M tokens",
    )
