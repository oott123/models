from __future__ import annotations

import re
from decimal import Decimal

from bs4 import BeautifulSoup, Tag

from models_pricing.core.fetch import RawDocument
from models_pricing.core.plugin import PluginContext
from models_pricing.core.schema import (
    FlatPrice,
    ModelPricing,
    PriceSet,
    PriceTier,
    PricingSource,
    ProviderPricing,
    TieredPrice,
)

PRICING_URL = "https://ai.google.dev/gemini-api/docs/pricing"

# The pricing page renders one `models-section` per model family, followed by a
# `<devsite-selector>` whose tabs are Standard/Batch/Flex/Priority. Only the
# Standard tab is exported: Batch/Flex are discounted and Priority is a premium
# service tier, and the export schema carries a single price per kind.
# A few families (Live audio, Veo, Lyria, Gemma) have no selector and a single
# bare table whose only paid column is the Standard price.
#
# https://ai.google.dev/gemini-api/docs/pricing.md.txt is a plain-text export of
# this page, but it lags the HTML: at the time of writing it omitted
# gemini-4-argon and several other models, so the HTML page is authoritative.
_STANDARD_TIER = "standard"

# Table row label prefix -> export price kind. Longest labels first so the
# "text input price" of embedding models is not swallowed by "input price".
_PRICE_LABELS = (
    ("text input price", "input"),
    ("input price", "input"),
    ("output price", "output"),
    ("context caching price", "cache_read"),
)

_MISSING_VALUES = {
    "",
    "-",
    "—",
    "n/a",
    "not available",
    "free of charge",
    "not supported",
    "yes",
    "no",
}

# Cells that price generated media by the image/frame/second/minute/request
# rather than by token; those per-unit rates must not be read as a per-1M-token
# price. "$0.50 (text / image / video)" is token pricing and does not match.
_MEDIA_UNIT = re.compile(
    r"per\s+(?:image|images|frame|frames|second|seconds|sec|min|minute|minutes|hour|hours|song|request|requests"
    r"|[\d.]+\s*(?:k|s|sec|min|minutes?|hours?))",
    re.I,
)
_AMOUNT = re.compile(r"\$([\d,]+(?:\.\d+)?)")
# Some tier rows omit the trailing "tokens" (e.g. "$18.00, prompts > 200k"),
# so the suffix is optional.
_TIER_QUALIFIER = re.compile(
    r"prompts\s*(?P<op><|<=|>|>=|≤|≥)\s*(?P<amount>[\d.,]+)\s*(?P<scale>[kKmM]?)\s*(?:tokens?)?",
    re.I,
)


class Plugin:
    provider_id = "google"
    provider_name = "Google"
    homepage = "https://ai.google.dev"
    sources = [
        PricingSource(url=PRICING_URL, description="Gemini Developer API pricing page"),
    ]

    def fetch(self, context: PluginContext) -> list[RawDocument]:
        return [context.fetch.get_text(PRICING_URL, cache_key="google-pricing")]

    def parse(
        self,
        documents: list[RawDocument],
        context: PluginContext,
    ) -> ProviderPricing:
        document = documents[0]
        soup = BeautifulSoup(document.content, "html.parser")
        models: list[ModelPricing] = []
        for section, nodes in _model_sections(soup):
            table = _standard_table(nodes)
            if table is None:
                continue
            prices = _prices_from_table(table, document)
            if not any((prices.input, prices.output, prices.cache_read)):
                continue
            heading = section.find("h2")
            name = heading.get_text(" ", strip=True) if heading else ""
            for model_id in _model_ids(section):
                models.append(
                    ModelPricing(
                        id=model_id,
                        name=name,
                        aliases=[],
                        currency="USD",
                        prices=prices,
                        metadata={"source_model_name": name},
                    )
                )

        return ProviderPricing(
            id=self.provider_id,
            name=self.provider_name,
            homepage=self.homepage,
            sources=[
                PricingSource(
                    url=source.url,
                    description=source.description,
                    retrieved_at=document.retrieved_at,
                )
                for source in self.sources
            ],
            models=models,
        )


def _model_sections(soup: BeautifulSoup) -> list[tuple[Tag, list[Tag]]]:
    """Each `models-section` heading paired with the sibling nodes up to the next one."""
    article = soup.select_one("div.devsite-article-body")
    container = article if article is not None else soup
    sections: list[tuple[Tag, list[Tag]]] = []
    current: tuple[Tag, list[Tag]] | None = None
    for node in container.find_all(recursive=False):
        if node.name == "div" and "models-section" in (node.get("class") or []):
            current = (node, [])
            sections.append(current)
        elif current is not None:
            current[1].append(node)
    return sections


def _model_ids(section: Tag) -> list[str]:
    return [code.get_text(strip=True) for code in section.find_all("code") if code.get_text(strip=True)]


def _standard_table(nodes: list[Tag]) -> Tag | None:
    for node in nodes:
        if node.name == "table":
            return node
    for node in nodes:
        for tab in node.find_all("section"):
            heading = tab.find("h3")
            if heading is not None and heading.get_text(strip=True).lower() == _STANDARD_TIER:
                return tab.find("table")
    return None


def _prices_from_table(table: Tag, document: RawDocument) -> PriceSet:
    prices: dict[str, FlatPrice | TieredPrice] = {}
    for row in table.find_all("tr"):
        cells = row.find_all("td")
        if len(cells) < 2:
            continue
        kind = _price_kind(cells[0].get_text(" ", strip=True))
        if kind is None or kind in prices:
            continue
        label = cells[0].get_text(" ", strip=True)
        price = _price(_cell_lines(cells[-1]), document, label)
        if price is not None:
            prices[kind] = price
    return PriceSet(
        input=prices.get("input"),
        output=prices.get("output"),
        cache_read=prices.get("cache_read"),
        cache_write=None,
        cache_write_long=None,
        implicit_cache_read=None,
    )


def _price_kind(label: str) -> str | None:
    lowered = label.lower()
    for prefix, kind in _PRICE_LABELS:
        if lowered.startswith(prefix):
            return kind
    return None


def _cell_lines(cell: Tag) -> list[str]:
    for br in cell.find_all("br"):
        br.replace_with("\n")
    return [line.strip() for line in cell.get_text("\n").split("\n") if line.strip()]


def _price(lines: list[str], document: RawDocument, label: str) -> FlatPrice | TieredPrice | None:
    segments = [(bounds, amount, text) for bounds, amount, text in (_segment(line) for line in lines) if amount is not None]
    if not segments:
        return None

    tiered = [segment for segment in segments if segment[0] is not None]
    if not tiered:
        # Several modality variants (e.g. text vs audio) but no token-count
        # qualifier: the export keeps one price per kind, so report the first.
        return FlatPrice(
            price=segments[0][1],
            source_url=document.url,
            source_retrieved_at=document.retrieved_at,
            source_effective_date=None,
            source_text=f"{label}: {segments[0][2]}",
        )
    if len(tiered) != len(segments):
        # Mixed qualified/unqualified rows within one price kind would produce
        # overlapping tiers; keep the qualified tiers and drop the rest.
        segments = tiered

    return TieredPrice(
        source_url=document.url,
        source_retrieved_at=document.retrieved_at,
        source_effective_date=None,
        source_text=f"{label}: " + "; ".join(text for _, _, text in segments),
        tiers=[PriceTier(min_input_tokens=bounds[0], max_input_tokens=bounds[1], price=amount) for bounds, amount, _ in segments],
    )


def _segment(line: str) -> tuple[tuple[int, int | None] | None, Decimal | None, str]:
    amount = _token_amount(line)
    if amount is None:
        return None, None, line
    return _tier_bounds(line), amount, line


def _token_amount(line: str) -> Decimal | None:
    lowered = line.strip().lower()
    if lowered in _MISSING_VALUES:
        return None
    # "Context caching price" combines the token rate with a separate hourly
    # storage fee that is not a per-token price.
    if "storage price" in lowered:
        return None
    if _MEDIA_UNIT.search(line):
        return None
    match = _AMOUNT.search(line)
    if match is None:
        return None
    return Decimal(match.group(1).replace(",", ""))


def _tier_bounds(line: str) -> tuple[int, int | None] | None:
    match = _TIER_QUALIFIER.search(line)
    if match is None:
        return None
    amount = Decimal(match.group("amount").replace(",", ""))
    scale = {"k": 1000, "m": 1000000}.get(match.group("scale").lower(), 1)
    tokens = int(amount * scale)
    operator = match.group("op")
    if operator in {"<=", "≤"}:
        return 0, tokens
    if operator == "<":
        return 0, tokens - 1
    if operator in {">=", "≥"}:
        return tokens, None
    return tokens + 1, None