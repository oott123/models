from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from models_pricing.core.fetch import FetchClient, RawDocument
from models_pricing.core.plugin import PluginContext
from models_pricing.plugins.anthropic import Plugin as AnthropicPlugin
from models_pricing.plugins.openai import Plugin as OpenAIPlugin
from models_pricing.plugins.zhipu import Plugin as ZhipuPlugin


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


def test_zhipu_fixture_parse(tmp_path: Path) -> None:
    content = Path("tests/fixtures/zhipu/app.js").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://bigmodel.cn/js/app.test.js",
        content=content,
        retrieved_at=datetime.now(UTC),
    )

    provider = ZhipuPlugin().parse([document], _context(tmp_path))

    model = next(model for model in provider.models if model.id == "glm-5-1")
    assert model.currency == "CNY"
    assert model.prices.input is not None
    assert model.prices.input.type == "tiered"
    assert model.prices.input.tiers[0].min_input_tokens == 0
    assert model.prices.input.tiers[0].max_input_tokens == 31999
    assert model.prices.input.tiers[0].price == 6
    assert model.prices.input.tiers[1].min_input_tokens == 32000
    assert model.prices.input.tiers[1].max_input_tokens is None
    assert model.prices.input.tiers[1].price == 8
    assert model.prices.output is not None
    assert model.prices.output.type == "tiered"
    assert model.prices.output.tiers[0].price == 24
    assert model.prices.cache_read is not None
    assert model.prices.cache_read.type == "tiered"
    assert model.prices.cache_read.tiers[0].price == Decimal("1.3")

    turbo = next(model for model in provider.models if model.id == "glm-5-turbo")
    assert turbo.prices.output is not None
    assert turbo.prices.output.type == "tiered"
    assert turbo.prices.output.tiers[1].price == 26

    glm47 = next(model for model in provider.models if model.id == "glm-4-7")
    assert glm47.prices.input is not None
    assert glm47.prices.input.type == "tiered"
    assert [tier.price for tier in glm47.prices.input.tiers] == [2, 3, 4]
