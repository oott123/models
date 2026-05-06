from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from models_pricing.core.fetch import FetchClient, RawDocument
from models_pricing.core.plugin import PluginContext
from models_pricing.plugins.anthropic import Plugin as AnthropicPlugin
from models_pricing.plugins.openai import Plugin as OpenAIPlugin


def _context(tmp_path: Path) -> PluginContext:
    return PluginContext(
        fetch=FetchClient(cache_dir=tmp_path),
        retrieved_at=datetime.now(UTC),
        cache_dir=tmp_path,
    )


def test_openai_fixture_parse(tmp_path: Path) -> None:
    html = Path("tests/fixtures/openai/pricing.html").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://developers.openai.com/api/docs/pricing.md",
        content=html,
        retrieved_at=datetime.now(UTC),
    )

    provider = OpenAIPlugin().parse([document], _context(tmp_path))

    model = next(model for model in provider.models if model.id == "gpt-4-1-mini")
    assert model.prices.input is not None
    assert model.prices.input.price == Decimal("0.40")
    assert model.prices.cache_read is not None
    assert model.prices.cache_read.price == Decimal("0.10")
    assert model.prices.cache_write is None

    mdx_model = next(model for model in provider.models if model.id == "gpt-5-5-272k-context-length")
    assert mdx_model.prices.input is not None
    assert mdx_model.prices.input.price == Decimal("5")


def test_anthropic_fixture_parse(tmp_path: Path) -> None:
    html = Path("tests/fixtures/anthropic/pricing.html").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://platform.claude.com/docs/en/about-claude/pricing.md",
        content=html,
        retrieved_at=datetime.now(UTC),
    )

    provider = AnthropicPlugin().parse([document], _context(tmp_path))

    model = next(model for model in provider.models if model.id == "claude-sonnet-4")
    assert model.id == "claude-sonnet-4"
    assert model.prices.input is not None
    assert model.prices.input.price == 3
    assert model.prices.cache_write is not None
    assert model.prices.cache_write.price == Decimal("3.75")
    assert model.prices.cache_write_long is not None
    assert model.prices.cache_write_long.price == 6
