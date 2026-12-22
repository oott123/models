from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from models_pricing.core.fetch import FetchClient, RawDocument
from models_pricing.core.plugin import PluginContext
from models_pricing.plugins.anthropic import Plugin as AnthropicPlugin
from models_pricing.plugins.cursor import Plugin as CursorPlugin
from models_pricing.plugins.deepseek import Plugin as DeepSeekPlugin
from models_pricing.plugins.google import Plugin as GooglePlugin
from models_pricing.plugins.google import _input_modalities as google_input_modalities
from models_pricing.plugins.kimi import Plugin as KimiPlugin
from models_pricing.plugins.minimax import Plugin as MinimaxPlugin
from models_pricing.plugins.openai import Plugin as OpenAIPlugin
from models_pricing.plugins.siliconflow import Plugin as SiliconFlowPlugin
from models_pricing.plugins.stepfun import Plugin as StepFunPlugin
from models_pricing.plugins.vercel import Plugin as VercelPlugin
from models_pricing.plugins.xai import Plugin as XAIPlugin
from models_pricing.plugins.xiaomi import Plugin as XiaomiPlugin
from models_pricing.plugins.zenmux import Plugin as ZenMuxPlugin
from models_pricing.plugins.zhipu import Plugin as ZhipuPlugin
from models_pricing.plugins.orcarouter import Plugin as OrcaRouterPlugin
from models_pricing.plugins.qwencloud import Plugin as QwenCloudPlugin
from models_pricing.plugins.bailian import Plugin as BailianPlugin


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

    mdx_model = next(model for model in provider.models if model.id == "gpt-5-5")
    assert mdx_model.name == "gpt-5.5"
    assert "gpt-5-5-272k-context-length" not in {model.id for model in provider.models}
    assert mdx_model.prices.input is not None
    assert mdx_model.prices.input.type == "tiered"
    assert mdx_model.prices.input.tiers[0].min_input_tokens == 0
    assert mdx_model.prices.input.tiers[0].max_input_tokens == 271999
    assert mdx_model.prices.input.tiers[0].price == Decimal("5")
    assert mdx_model.prices.input.tiers[1].min_input_tokens == 272000
    assert mdx_model.prices.input.tiers[1].max_input_tokens is None
    assert mdx_model.prices.input.tiers[1].price == Decimal("10")
    assert mdx_model.prices.cache_read is not None
    assert mdx_model.prices.cache_read.type == "tiered"
    assert mdx_model.prices.cache_read.tiers[1].price == Decimal("1.0")
    assert mdx_model.prices.output is not None
    assert mdx_model.prices.output.type == "tiered"
    assert mdx_model.prices.output.tiers[1].price == Decimal("45.0")

    gpt55pro = next(model for model in provider.models if model.id == "gpt-5-5-pro")
    assert gpt55pro.prices.input is not None
    assert gpt55pro.prices.input.type == "tiered"
    assert [tier.price for tier in gpt55pro.prices.input.tiers] == [Decimal("30"), Decimal("60")]
    assert gpt55pro.prices.output is not None
    assert gpt55pro.prices.output.type == "tiered"
    assert [tier.price for tier in gpt55pro.prices.output.tiers] == [Decimal("180"), Decimal("270.0")]

    gpt56 = next(model for model in provider.models if model.id == "gpt-5-6-sol")
    assert gpt56.prices.input is not None
    assert [tier.price for tier in gpt56.prices.input.tiers] == [Decimal("4"), Decimal("8")]
    assert gpt56.prices.cache_read is not None
    assert [tier.price for tier in gpt56.prices.cache_read.tiers] == [Decimal("0.4"), Decimal("0.8")]
    assert gpt56.prices.cache_write is not None
    assert [tier.price for tier in gpt56.prices.cache_write.tiers] == [Decimal("5.00"), Decimal("10.00")]
    assert gpt56.prices.output is not None
    assert [tier.price for tier in gpt56.prices.output.tiers] == [Decimal("20"), Decimal("30")]

    terra = next(model for model in provider.models if model.id == "gpt-5-6-terra")
    assert terra.name == "gpt-5.6-terra"
    assert terra.prices.input is not None
    assert [tier.price for tier in terra.prices.input.tiers] == [Decimal("2.00"), Decimal("4.00")]
    assert terra.prices.input.tiers[1].min_input_tokens == 272000
    assert terra.prices.cache_read is not None
    assert [tier.price for tier in terra.prices.cache_read.tiers] == [Decimal("0.20"), Decimal("0.40")]
    assert terra.prices.cache_write is not None
    assert [tier.price for tier in terra.prices.cache_write.tiers] == [Decimal("2.50"), Decimal("5.00")]
    assert terra.prices.output is not None
    assert [tier.price for tier in terra.prices.output.tiers] == [Decimal("12.00"), Decimal("18.00")]

    luna = next(model for model in provider.models if model.id == "gpt-5-6-luna")
    assert luna.prices.input is not None
    assert [tier.price for tier in luna.prices.input.tiers] == [Decimal("0.20"), Decimal("0.40")]
    assert luna.prices.cache_read is not None
    assert [tier.price for tier in luna.prices.cache_read.tiers] == [Decimal("0.02"), Decimal("0.04")]
    assert luna.prices.cache_write is not None
    assert [tier.price for tier in luna.prices.cache_write.tiers] == [Decimal("0.25"), Decimal("0.50")]
    assert luna.prices.output is not None
    assert [tier.price for tier in luna.prices.output.tiers] == [Decimal("1.20"), Decimal("1.80")]

    # The cache-write columns are published per TTL (30m/12h); the 30m tier is
    # the default cache_write and the 12h tier the long-retention cache_write_long.
    terra61 = next(model for model in provider.models if model.id == "gpt-6-1-terra")
    assert terra61.prices.input is not None
    assert [tier.price for tier in terra61.prices.input.tiers] == [Decimal("1.00"), Decimal("2.00")]
    assert terra61.prices.cache_read is not None
    assert [tier.price for tier in terra61.prices.cache_read.tiers] == [Decimal("0.05"), Decimal("0.10")]
    assert terra61.prices.cache_write is not None
    assert [tier.price for tier in terra61.prices.cache_write.tiers] == [Decimal("1.25"), Decimal("2.50")]
    assert terra61.prices.cache_write_long is not None
    assert [tier.price for tier in terra61.prices.cache_write_long.tiers] == [Decimal("2.50"), Decimal("5.00")]
    assert terra61.prices.output is not None
    assert [tier.price for tier in terra61.prices.output.tiers] == [Decimal("5.00"), Decimal("7.50")]

    # Models without cache-write pricing keep both cache-write keys empty.
    assert mdx_model.prices.cache_write is None
    assert mdx_model.prices.cache_write_long is None



def test_openai_model_pages_set_limits(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://developers.openai.com/api/docs/pricing.md",
            content=Path("tests/fixtures/openai/pricing.html").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://developers.openai.com/api/docs/models/all.md",
            content=Path("tests/fixtures/openai/models-all.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        *(
            RawDocument(
                url=f"https://developers.openai.com/api/docs/models/{name}.md",
                content=Path(f"tests/fixtures/openai/models/{name}.md").read_text(encoding="utf-8"),
                retrieved_at=retrieved_at,
            )
            for name in (
                "gpt-5",
                "gpt-5.5",
                "gpt-5.2-pro",
                "gpt-5.3-codex",
                "gpt-5-pro",
                "gpt-realtime-2.1",
                "gpt-image-2",
            )
        ),
    ]

    provider = OpenAIPlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    gpt5 = models["gpt-5"]
    assert gpt5.limits.context_tokens == 400000
    assert gpt5.limits.max_input_tokens == 272000
    assert gpt5.limits.max_output_tokens == 128000
    assert gpt5.input_modalities == ["text", "image"]

    realtime = models["gpt-realtime-2-1"]
    assert realtime.limits.context_tokens == 128000
    assert realtime.limits.max_input_tokens is None
    assert realtime.limits.max_output_tokens == 32000
    assert realtime.input_modalities == ["text", "image", "audio"]

    image = models["gpt-image-2"]
    assert image.limits.context_tokens is None
    assert image.limits.max_output_tokens is None
    assert image.input_modalities == ["text", "image"]

    # Dated snapshots have no page of their own and get no official limits.
    snapshot = models["gpt-4-1-2025-04-14"]
    assert snapshot.limits.context_tokens is None
    assert snapshot.input_modalities is None
    assert snapshot.reasoning_efforts is None

    # "Reasoning.effort supports: minimal, low, medium, and high."
    assert gpt5.reasoning_efforts == ["minimal", "low", "medium", "high"]
    assert gpt5.default_reasoning_effort is None
    # "... supports: none, low, medium (default), high and xhigh."
    assert models["gpt-5-5"].reasoning_efforts == ["none", "low", "medium", "high", "xhigh"]
    assert models["gpt-5-5"].default_reasoning_effort == "medium"
    # "supports reasoning.effort: medium, high, xhigh."
    assert models["gpt-5-2-pro"].reasoning_efforts == ["medium", "high", "xhigh"]
    # "supports `low`, `medium`, `high`, and `xhigh` reasoning effort settings"
    assert models["gpt-5-3-codex"].reasoning_efforts == ["low", "medium", "high", "xhigh"]
    # "defaults to (and only supports) `reasoning.effort: high`"
    assert models["gpt-5-pro"].reasoning_efforts == ["high"]
    assert models["gpt-5-pro"].default_reasoning_effort == "high"
    # Only "configurable reasoning effort" without levels.
    assert realtime.reasoning_efforts is None
    assert image.reasoning_efforts is None


def test_openai_index_lists_model_pages() -> None:
    from models_pricing.plugins.openai import _indexed_model_ids

    index = RawDocument(
        url="https://developers.openai.com/api/docs/models/all.md",
        content=Path("tests/fixtures/openai/models-all.md").read_text(encoding="utf-8"),
        retrieved_at=datetime.now(UTC),
    )
    model_ids = _indexed_model_ids(index)
    assert {"gpt-5", "gpt-realtime-2.1", "gpt-image-2"} <= set(model_ids)
    assert "compare" not in model_ids

def test_deepseek_thinking_guide_sets_efforts_for_every_model(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://api-docs.deepseek.com/zh-cn/quick_start/pricing",
            content=Path("tests/fixtures/deepseek/pricing.html").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://api-docs.deepseek.com/zh-cn/guides/thinking_mode",
            content=Path("tests/fixtures/deepseek/thinking-mode.html").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
    ]

    provider = DeepSeekPlugin().parse(documents, _context(tmp_path))

    assert {model.id for model in provider.models} == {"deepseek-flash", "deepseek-v4-pro"}
    for model in provider.models:
        assert model.reasoning_efforts == ["low", "high", "max"]
        assert model.default_reasoning_effort == "high"


def test_deepseek_fixture_parse(tmp_path: Path) -> None:
    html = Path("tests/fixtures/deepseek/pricing.html").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://api-docs.deepseek.com/zh-cn/quick_start/pricing",
        content=html,
        retrieved_at=datetime.now(UTC),
    )

    provider = DeepSeekPlugin().parse([document], _context(tmp_path))

    assert provider.id == "deepseek"
    assert len(provider.models) == 2

    # Footnote markers ("deepseek-flash (1)") must not leak into the model id.
    flash = next(model for model in provider.models if model.id == "deepseek-flash")
    assert flash.name == "deepseek-flash"
    assert flash.currency == "CNY"
    assert flash.metadata["model_version"] == "DeepSeek-V4.1-Flash-1017"
    assert flash.limits.context_tokens == 1000000
    assert flash.limits.max_output_tokens == 384000
    assert flash.input_modalities == ["text", "image"]
    # The page lists peak (高峰时段) and off-peak (空闲时段) prices; the peak
    # price is the nominal one and must win over the halved off-peak figure.
    assert flash.prices.input is not None
    assert flash.prices.input.price == Decimal("2")
    assert flash.prices.cache_read is not None
    assert flash.prices.cache_read.price == Decimal("0.04")
    assert flash.prices.output is not None
    assert flash.prices.output.price == Decimal("8")
    assert flash.prices.input.source_text == "Input: 2元 / 1M tokens"

    pro = next(model for model in provider.models if model.id == "deepseek-v4-pro")
    assert pro.currency == "CNY"
    assert pro.metadata["model_version"] == "DeepSeek-V4-Pro-0813"
    assert pro.limits.context_tokens == 1000000
    assert pro.input_modalities == ["text"]
    assert pro.prices.input is not None
    assert pro.prices.input.price == Decimal("9.0")
    assert pro.prices.cache_read is not None
    assert pro.prices.cache_read.price == Decimal("0.30")
    assert pro.prices.output is not None
    assert pro.prices.output.price == Decimal("27.0")


def test_anthropic_fixture_parse(tmp_path: Path) -> None:
    html = Path("tests/fixtures/anthropic/pricing.html").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://platform.claude.com/docs/en/about-claude/pricing.md",
        content=html,
        retrieved_at=datetime.now(UTC),
    )

    provider = AnthropicPlugin().parse([document], _context(tmp_path))

    model = next(model for model in provider.models if model.id == "claude-sonnet-4-5")
    assert model.id == "claude-sonnet-4-5"
    assert model.prices.input is not None
    assert model.prices.input.price == 3
    assert model.prices.cache_write is not None
    assert model.prices.cache_write.price == Decimal("3.75")
    assert model.prices.cache_write_long is not None
    assert model.prices.cache_write_long.price == 6

    opus41 = next(model for model in provider.models if model.id == "claude-opus-4-1")
    assert opus41.name == "Claude Opus 4.1"
    assert opus41.metadata["deprecated"] is True

    model_ids = {model.id for model in provider.models}
    assert {"claude-mythos-5", "claude-mythos-5-1", "claude-mythos-5-2", "claude-opus-4", "claude-sonnet-4"} <= model_ids
    assert not any("retired" in model_id or "limited-availability" in model_id for model_id in model_ids)

    opus5 = next(model for model in provider.models if model.id == "claude-opus-5")
    assert opus5.prices.input is not None
    assert opus5.prices.input.price == Decimal("5")
    assert opus5.prices.output is not None
    assert opus5.prices.output.price == Decimal("25")
    assert opus5.prices.cache_read is not None
    assert opus5.prices.cache_read.price == Decimal("0.5")
    assert opus5.prices.cache_write is not None
    assert opus5.prices.cache_write.price == Decimal("6.25")
    assert opus5.prices.cache_write_long is not None
    assert opus5.prices.cache_write_long.price == Decimal("10")

    # Cache read cells carry a footnote marker ("$0.25 / MTok<sup>1</sup>") that
    # must not leak into the parsed price.
    fable51 = next(model for model in provider.models if model.id == "claude-fable-5-1")
    assert fable51.prices.cache_read is not None
    assert fable51.prices.cache_read.price == Decimal("0.25")


def test_anthropic_haiku55_prompt_length_tiers(tmp_path: Path) -> None:
    html = Path("tests/fixtures/anthropic/pricing.html").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://platform.claude.com/docs/en/about-claude/pricing.md",
        content=html,
        retrieved_at=datetime.now(UTC),
    )

    provider = AnthropicPlugin().parse([document], _context(tmp_path))

    # The two prompt-length rows must merge into a single entry, not two models.
    haiku_ids = [model.id for model in provider.models if "haiku-5-5" in model.id]
    assert haiku_ids == ["claude-haiku-5-5"]

    model = next(model for model in provider.models if model.id == "claude-haiku-5-5")
    assert model.name == "Claude Haiku 5.5"
    assert model.metadata["tiered_by_prompt_length"] is True

    assert model.prices.input is not None
    assert model.prices.input.type == "tiered"
    assert model.prices.input.basis == "input_tokens"
    assert [(tier.min_input_tokens, tier.max_input_tokens, tier.price) for tier in model.prices.input.tiers] == [
        (0, 100000, Decimal("0.10")),
        (100001, None, Decimal("0.50")),
    ]

    assert model.prices.output is not None
    assert model.prices.output.type == "tiered"
    assert [tier.price for tier in model.prices.output.tiers] == [Decimal("0.50"), Decimal("2.50")]

    assert model.prices.cache_read is not None
    assert model.prices.cache_read.type == "tiered"
    assert [tier.price for tier in model.prices.cache_read.tiers] == [Decimal("0.01"), Decimal("0.05")]

    assert model.prices.cache_write is not None
    assert model.prices.cache_write.type == "tiered"
    assert [tier.price for tier in model.prices.cache_write.tiers] == [Decimal("0.125"), Decimal("0.625")]

    assert model.prices.cache_write_long is not None
    assert model.prices.cache_write_long.type == "tiered"
    assert [tier.price for tier in model.prices.cache_write_long.tiers] == [Decimal("0.20"), Decimal("1")]


def test_anthropic_opus5_page_parse(tmp_path: Path) -> None:
    document = RawDocument(
        url="https://www.anthropic.com/claude/opus",
        content=(
            "<html><body>Claude Opus 5 is available. Pricing for Opus 5 starts at "
            "$5 per million input tokens and $25 per million output tokens.</body></html>"
        ),
        retrieved_at=datetime.now(UTC),
    )
    provider = AnthropicPlugin().parse([document], _context(tmp_path))
    model = next(model for model in provider.models if model.id == "claude-opus-5")
    assert model.prices.input is not None
    assert model.prices.input.price == Decimal("5")
    assert model.prices.output is not None
    assert model.prices.output.price == Decimal("25")


def test_anthropic_fetch_pair_keeps_cache_pricing(tmp_path: Path) -> None:
    html = Path("tests/fixtures/anthropic/pricing.html").read_text(encoding="utf-8")
    pricing_doc = RawDocument(
        url="https://platform.claude.com/docs/en/about-claude/pricing.md",
        content=html,
        retrieved_at=datetime.now(UTC),
    )
    opus_doc = RawDocument(
        url="https://www.anthropic.com/claude/opus",
        content=(
            "<html><body>Claude Opus 5 is available. Pricing for Opus 5 starts at "
            "$5 per million input tokens and $25 per million output tokens.</body></html>"
        ),
        retrieved_at=datetime.now(UTC),
    )
    provider = AnthropicPlugin().parse([pricing_doc, opus_doc], _context(tmp_path))
    model = next(model for model in provider.models if model.id == "claude-opus-5")
    assert model.prices.cache_read is not None
    assert model.prices.cache_read.price == Decimal("0.5")
    assert model.prices.cache_write is not None
    assert model.prices.cache_write.price == Decimal("6.25")
    assert model.prices.cache_write_long is not None
    assert model.prices.cache_write_long.price == Decimal("10")
    assert model.prices.input.source_url.startswith("https://platform.claude.com")


def test_anthropic_models_overview_sets_limits(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://platform.claude.com/docs/en/about-claude/pricing.md",
            content=Path("tests/fixtures/anthropic/pricing.html").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://platform.claude.com/docs/en/about-claude/models/overview.md",
            content=Path("tests/fixtures/anthropic/models-overview.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
    ]

    provider = AnthropicPlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    # Latest models appear in the feature comparison table.
    sonnet55 = models["claude-sonnet-5-5"]
    assert sonnet55.limits.context_tokens == 1000000
    assert sonnet55.limits.max_output_tokens == 128000
    assert sonnet55.limits.max_input_tokens is None
    assert sonnet55.input_modalities is None

    # Retired models only appear in the all-models table, with linked status notes.
    opus41 = models["claude-opus-4-1"]
    assert opus41.limits.context_tokens == 200000
    assert opus41.limits.max_output_tokens == 32000
    # Without the effort page, effort levels stay unknown.
    assert sonnet55.reasoning_efforts is None
    assert sonnet55.default_reasoning_effort is None


def test_anthropic_effort_page_sets_levels(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(url=url, content=Path(path).read_text(encoding="utf-8"), retrieved_at=retrieved_at)
        for url, path in (
            ("https://platform.claude.com/docs/en/about-claude/pricing.md", "tests/fixtures/anthropic/pricing.html"),
            (
                "https://platform.claude.com/docs/en/about-claude/models/overview.md",
                "tests/fixtures/anthropic/models-overview.md",
            ),
            ("https://platform.claude.com/docs/en/build-with-claude/effort.md", "tests/fixtures/anthropic/effort.md"),
        )
    ]

    provider = AnthropicPlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    # The effort page lists Opus 5.5 among the models that default to `medium`.
    assert models["claude-opus-5-5"].reasoning_efforts == ["low", "medium", "high", "xhigh", "max"]
    assert models["claude-opus-5-5"].default_reasoning_effort == "medium"
    # "Claude 4.7 and later models support both levels."
    assert models["claude-opus-4-7"].reasoning_efforts == ["low", "medium", "high", "xhigh", "max"]
    # Opus 4.6 is listed for max but not for xhigh.
    assert models["claude-opus-4-6"].reasoning_efforts == ["low", "medium", "high", "max"]
    # "Every other model that supports effort defaults to `high`", including
    # models absent from the overview's "Default effort" row.
    assert models["claude-opus-4-6"].default_reasoning_effort == "high"
    assert models["claude-sonnet-5"].default_reasoning_effort == "high"
    assert models["claude-opus-4-5"].default_reasoning_effort == "high"
    # supportedModels pins Opus 4.5 as "claude-opus-4-5-20251101".
    assert models["claude-opus-4-5"].reasoning_efforts == ["low", "medium", "high"]
    # Models the effort page does not list do not accept effort.
    assert models["claude-haiku-4-5"].reasoning_efforts == []
    assert models["claude-haiku-4-5"].default_reasoning_effort is None


def test_zhipu_fixture_parse(tmp_path: Path) -> None:
    content = Path("tests/fixtures/zhipu/pricing.md").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://docs.bigmodel.cn/cn/guide/start/pricing.md",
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
    assert glm47.prices.input.basis == "input_output_tokens"
    assert [tier.price for tier in glm47.prices.input.tiers] == [2, 3, 4]
    assert glm47.prices.input.tiers[0].min_input_tokens == 0
    assert glm47.prices.input.tiers[0].max_input_tokens == 31999
    assert glm47.prices.input.tiers[0].min_output_tokens == 0
    assert glm47.prices.input.tiers[0].max_output_tokens == 199
    assert glm47.prices.input.tiers[1].min_input_tokens == 0
    assert glm47.prices.input.tiers[1].max_input_tokens == 31999
    assert glm47.prices.input.tiers[1].min_output_tokens == 200
    assert glm47.prices.input.tiers[1].max_output_tokens is None
    assert glm47.prices.input.tiers[2].min_input_tokens == 32000
    assert glm47.prices.input.tiers[2].max_input_tokens == 199999
    assert glm47.prices.input.tiers[2].min_output_tokens is None
    assert glm47.prices.input.tiers[2].max_output_tokens is None

    # GLM-5.2 rows carry no 输入/输出 range (only a context-window marker);
    # they must collapse to flat prices instead of boundless tiers.
    glm52 = next(model for model in provider.models if model.id == "glm-5-2")
    assert glm52.prices.input is not None
    assert glm52.prices.input.type == "flat"
    assert glm52.prices.input.price == 8
    assert glm52.prices.output is not None
    assert glm52.prices.output.type == "flat"
    assert glm52.prices.output.price == 28
    assert glm52.prices.cache_read is not None
    assert glm52.prices.cache_read.type == "flat"
    assert glm52.prices.cache_read.price == 2

    # A row whose 上下文 cell names a context window (not a 输入/输出 token
    # range) is a flat price, not a boundless tier.
    flash = next(model for model in provider.models if model.id == "glm-5-3-flash")
    assert flash.name == "GLM-5.3-Flash"
    assert flash.prices.input is not None
    assert flash.prices.input.type == "flat"
    assert flash.prices.input.price == Decimal("0.8")
    assert flash.prices.output is not None
    assert flash.prices.output.type == "flat"
    assert flash.prices.output.price == Decimal("2.8")
    assert flash.prices.cache_read is not None
    assert flash.prices.cache_read.type == "flat"
    assert flash.prices.cache_read.price == Decimal("0.23")


def test_zhipu_model_pages_capabilities(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(url=url, content=Path(path).read_text(encoding="utf-8"), retrieved_at=retrieved_at)
        for url, path in (
            ("https://docs.bigmodel.cn/cn/guide/start/pricing.md", "tests/fixtures/zhipu/pricing.md"),
            ("https://docs.bigmodel.cn/cn/guide/start/model-overview.md", "tests/fixtures/zhipu/model-overview.md"),
            (
                "https://docs.bigmodel.cn/cn/guide/models/text/glm-4.md",
                "tests/fixtures/zhipu/model-text-glm-4.md",
            ),
            (
                "https://docs.bigmodel.cn/cn/guide/models/vlm/glm-5v-turbo.md",
                "tests/fixtures/zhipu/model-vlm-glm-5v-turbo.md",
            ),
            (
                "https://docs.bigmodel.cn/cn/guide/models/text/glm-5.3.md",
                "tests/fixtures/zhipu/model-text-glm-5.3.md",
            ),
        )
    ]

    provider = ZhipuPlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    # Limits come from the overview row; "文件" input maps to the PDF modality.
    turbo = models["glm-5v-turbo"]
    assert turbo.limits.context_tokens == 200000
    assert turbo.limits.max_output_tokens == 128000
    assert turbo.limits.max_input_tokens is None
    assert turbo.input_modalities == ["text", "image", "video", "pdf"]

    # GLM-4-Plus has no overview row; its own tab on the GLM-4 page supplies the cards.
    plus = models["glm-4-plus"]
    assert plus.limits.context_tokens == 128000
    assert plus.limits.max_output_tokens == 4000
    assert plus.input_modalities == ["text"]

    # The overview row beats the series page for a model it lists.
    flashx = models["glm-4-flashx-250414"]
    assert flashx.limits.max_output_tokens == 16000

    # Overview rows linking to a page that was not fetched keep limits only.
    glm51 = models["glm-5-1"]
    assert glm51.limits.context_tokens == 200000
    assert glm51.input_modalities is None
    assert glm51.reasoning_efforts is None

    # The GLM-5.3 page's thinking parameter table gives levels and default.
    glm53 = models["glm-5-3"]
    assert glm53.reasoning_efforts == ["low", "high", "max"]
    assert glm53.default_reasoning_effort == "max"
    # Pages without that table leave efforts unknown.
    assert flashx.reasoning_efforts is None
    assert flashx.default_reasoning_effort is None


def test_kimi_parameter_reference_sets_efforts(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://platform.kimi.com/docs/pricing/chat",
            content=Path("tests/fixtures/kimi/pricing-chat.html").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://platform.kimi.com/docs/api/models-overview.md",
            content=Path("tests/fixtures/kimi/models-overview.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
    ]

    provider = KimiPlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    # The "K3 系列" column covers the models named in the sentence above the table.
    assert models["kimi-k3-1-pro"].reasoning_efforts == ["low", "high", "max"]
    assert models["kimi-k3-1-pro"].default_reasoning_effort == "max"
    assert models["kimi-k3"].reasoning_efforts == ["low", "high", "max"]
    # "不支持" means effort is not adjustable.
    assert models["kimi-k2-6"].reasoning_efforts == []
    assert models["kimi-k2-6"].default_reasoning_effort is None
    # kimi-k2.7-code-highspeed shares the kimi-k2.7-code column.
    assert models["kimi-k2-7-code-highspeed"].reasoning_efforts == []


def test_kimi_fixture_parse(tmp_path: Path) -> None:
    document = RawDocument(
        url="https://platform.kimi.com/docs/pricing/chat",
        content=Path("tests/fixtures/kimi/pricing-chat.html").read_text(encoding="utf-8"),
        retrieved_at=datetime.now(UTC),
    )

    provider = KimiPlugin().parse([document], _context(tmp_path))

    assert len(provider.models) == 6

    k3 = next(model for model in provider.models if model.id == "kimi-k3")
    assert k3.name == "kimi-k3"
    assert k3.currency == "CNY"
    assert k3.prices.input is not None
    assert k3.prices.input.price == Decimal("20.00")
    assert k3.prices.cache_read is not None
    assert k3.prices.cache_read.price == Decimal("2.00")
    assert k3.prices.cache_write is not None
    assert k3.prices.cache_write.price == Decimal("20.00")
    assert k3.prices.cache_write_long is not None
    assert k3.prices.cache_write_long.price == Decimal("40.00")
    assert k3.prices.output is not None
    assert k3.prices.output.price == 100
    assert k3.limits.context_tokens == 1048576

    k31_pro = next(model for model in provider.models if model.id == "kimi-k3-1-pro")
    assert k31_pro.name == "kimi-k3.1-pro"
    assert k31_pro.prices.input is not None
    assert k31_pro.prices.input.price == Decimal("13.00")
    assert k31_pro.prices.cache_read is not None
    assert k31_pro.prices.cache_read.price == Decimal("1.30")
    assert k31_pro.prices.output is not None
    assert k31_pro.prices.output.price == Decimal("68.00")
    assert k31_pro.limits.context_tokens == 1048576

    k26 = next(model for model in provider.models if model.id == "kimi-k2-6")
    assert k26.name == "kimi-k2.6"
    assert k26.currency == "CNY"
    assert k26.prices.input is not None
    assert k26.prices.input.price == Decimal("6.50")
    assert k26.prices.cache_read is not None
    assert k26.prices.cache_read.price == Decimal("1.10")
    assert k26.prices.output is not None
    assert k26.prices.output.price == 27
    assert k26.prices.cache_write is None
    assert k26.prices.cache_write_long is None
    assert k26.limits.context_tokens == 262144

    k27_highspeed = next(model for model in provider.models if model.id == "kimi-k2-7-code-highspeed")
    assert k27_highspeed.prices.input is not None
    assert k27_highspeed.prices.input.price == 13
    assert k27_highspeed.prices.cache_read is not None
    assert k27_highspeed.prices.cache_read.price == Decimal("2.60")
    assert k27_highspeed.prices.output is not None
    assert k27_highspeed.prices.output.price == 54


def test_xiaomi_fixture_parse(tmp_path: Path) -> None:
    content = Path("tests/fixtures/xiaomi/pricing.md").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://platform.xiaomimimo.com/static/docs/pricing.md",
        content=content,
        retrieved_at=datetime.now(UTC),
    )

    provider = XiaomiPlugin().parse([document], _context(tmp_path))

    pro = next(model for model in provider.models if model.id == "mimo-v2-5-pro")
    assert pro.currency == "CNY"
    assert pro.prices.input is not None
    assert pro.prices.input.type == "tiered"
    assert pro.prices.input.tiers[0].min_input_tokens == 0
    assert pro.prices.input.tiers[0].max_input_tokens == 256000
    assert pro.prices.input.tiers[0].price == 7
    assert pro.prices.input.tiers[1].min_input_tokens == 256001
    assert pro.prices.input.tiers[1].max_input_tokens is None
    assert pro.prices.input.tiers[1].price == 14
    assert pro.prices.cache_read is not None
    assert pro.prices.cache_read.type == "tiered"
    assert pro.prices.cache_read.tiers[0].price == Decimal("1.40")
    assert pro.prices.output is not None
    assert pro.prices.output.type == "tiered"
    assert pro.prices.output.tiers[1].price == 42
    assert pro.prices.cache_write is None
    assert pro.metadata["pricing_region"] == "domestic"
    assert pro.metadata["overseas_pricing"]["currency"] == "USD"
    assert pro.metadata["overseas_pricing"]["prices_per_1m_tokens"]["input"][0]["price"] == Decimal("1.00")

    flash = next(model for model in provider.models if model.id == "mimo-v2-flash")
    assert flash.prices.input is not None
    assert flash.prices.input.type == "flat"
    assert flash.prices.input.price == Decimal("0.70")
    assert flash.prices.output is not None
    assert flash.prices.output.price == Decimal("2.10")

    model_ids = {model.id for model in provider.models}
    assert "mimo-v2-5-tts" not in model_ids
    assert "mimo-v2-5-tts-voiceclone" not in model_ids
    assert "mimo-v2-5-tts-voicedesign" not in model_ids
    assert "mimo-v2-tts" not in model_ids


def test_xiaomi_current_fixture_parse(tmp_path: Path) -> None:
    content = Path("tests/fixtures/xiaomi/pricing-current.html").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://mimo.mi.com/docs/en-US/price/pay-as-you-go",
        content=content,
        retrieved_at=datetime.now(UTC),
    )

    provider = XiaomiPlugin().parse([document], _context(tmp_path))

    pro = next(model for model in provider.models if model.id == "mimo-v2-6-pro")
    assert pro.prices.input is not None
    assert pro.prices.input.type == "flat"
    assert pro.prices.input.price == 3
    assert pro.prices.cache_read is not None
    assert pro.prices.cache_read.price == Decimal("0.025")
    assert pro.prices.output is not None
    assert pro.prices.output.price == 6
    assert pro.metadata["overseas_pricing"]["prices_per_1m_tokens"]["input"][0]["price"] == Decimal("0.435")

    flash = next(model for model in provider.models if model.id == "mimo-v2-6-flash")
    assert flash.prices.input is not None
    assert flash.prices.input.price == 1
    assert flash.prices.output is not None
    assert flash.prices.output.price == 2

    ultraspeed = next(model for model in provider.models if model.id == "mimo-v2-6-pro-ultraspeed")
    assert ultraspeed.prices.input is not None
    assert ultraspeed.prices.input.price == 30
    assert ultraspeed.prices.cache_read is not None
    assert ultraspeed.prices.cache_read.price == Decimal("0.25")
    assert ultraspeed.prices.output is not None
    assert ultraspeed.prices.output.price == 60

    # The page retired the v2.5 line; only the v2.6 models carry prices.
    assert {model.id for model in provider.models} == {
        "mimo-v2-6-flash",
        "mimo-v2-6-pro",
        "mimo-v2-6-pro-ultraspeed",
    }


def test_xiaomi_model_list_limits(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://mimo.mi.com/docs/en-US/price/pay-as-you-go",
            content=Path("tests/fixtures/xiaomi/pricing-current.html").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://platform.xiaomimimo.com/api/v1/models",
            content=Path("tests/fixtures/xiaomi/models.json").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
            content_type="application/json",
        ),
    ]

    provider = XiaomiPlugin().parse(documents, _context(tmp_path))

    pro = next(model for model in provider.models if model.id == "mimo-v2-6-pro")
    assert pro.limits.context_tokens == 1048576
    assert pro.limits.max_output_tokens == 131072
    assert pro.limits.max_input_tokens is None
    # architecture.modality reads "any->text"; input_modalities is the source.
    assert pro.input_modalities == ["text", "image", "video", "audio"]
    assert pro.prices.input is not None
    assert pro.prices.input.price == 3


def test_vercel_fixture_parse(tmp_path: Path) -> None:
    content = Path("tests/fixtures/vercel/models.json").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://ai-gateway.vercel.sh/v1/models",
        content=content,
        retrieved_at=datetime.now(UTC),
        content_type="application/json",
    )

    provider = VercelPlugin().parse([document], _context(tmp_path))

    claude = next(model for model in provider.models if model.id == "anthropic/claude-sonnet-4.5")
    assert claude.name == "Claude Sonnet 4.5"
    assert claude.prices.input is not None
    assert claude.prices.input.type == "tiered"
    assert claude.prices.input.basis == "input_tokens"
    assert claude.prices.input.tiers[0].max_input_tokens == 200000
    assert claude.prices.input.tiers[1].min_input_tokens == 200001
    assert [tier.price for tier in claude.prices.input.tiers] == [Decimal("3"), Decimal("6")]
    assert claude.prices.output is not None
    assert claude.prices.output.type == "tiered"
    assert claude.prices.output.basis == "input_tokens"
    assert claude.prices.output.tiers[0].min_output_tokens is None
    assert claude.prices.output.tiers[0].max_input_tokens == 200000
    assert [tier.price for tier in claude.prices.output.tiers] == [Decimal("15"), Decimal("22.5")]
    assert claude.prices.cache_read is not None
    assert claude.prices.cache_write is not None
    assert claude.limits.context_tokens == 1000000
    assert claude.limits.max_output_tokens == 64000
    assert claude.limits.max_input_tokens is None
    assert claude.input_modalities == ["text", "image", "pdf"]

    flat = next(model for model in provider.models if model.id == "alibaba/qwen-3-14b")
    assert flat.prices.input is not None
    assert flat.prices.input.type == "flat"
    assert flat.prices.input.price == Decimal("0.12")
    assert flat.prices.output is not None
    assert flat.prices.output.price == Decimal("0.24")

    fallback = next(model for model in provider.models if model.id == "spacexai/grok-4.20-non-reasoning-beta")
    assert fallback.prices.cache_read is not None
    assert fallback.prices.cache_read.type == "tiered"
    assert fallback.prices.cache_read.tiers[0].max_input_tokens == 200000
    assert [tier.price for tier in fallback.prices.cache_read.tiers] == [Decimal("0.2"), Decimal("0.4")]

    assert "bfl/flux-kontext-pro" not in {model.id for model in provider.models}

    models = {model.id: model for model in provider.models}
    assert models["openai/gpt-5"].reasoning_efforts == ["minimal", "low", "medium", "high"]
    assert models["openai/gpt-5"].default_reasoning_effort is None
    # A toggle-only model thinks but has no effort levels.
    assert models["alibaba/qwen-3-14b"].reasoning_efforts == []
    assert models["inception/mercury-3"].reasoning_efforts == ["instant", "low", "medium", "high"]
    assert models["alibaba/qwen3-coder-30b-a3b"].reasoning_efforts is None


def test_stepfun_reasoning_guide_sets_efforts(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://platform.stepfun.com/docs/zh/guides/pricing/details.md",
            content=Path("tests/fixtures/stepfun/details.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://platform.stepfun.com/docs/zh/guides/developer/reasoning.md",
            content=Path("tests/fixtures/stepfun/reasoning.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
    ]

    provider = StepFunPlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    assert models["step-5"].reasoning_efforts == ["low", "medium", "high", "xhigh", "max"]
    # The "Step 5 Preview、Step 3.7 Flash" row names two models in one cell.
    assert models["step-5-preview"].reasoning_efforts == ["low", "medium", "high"]
    assert models["step-3-7-flash"].reasoning_efforts == ["low", "medium", "high"]
    assert models["step-3-5-flash"].reasoning_efforts == ["low", "high"]
    # The guide names no default level, and the dated snapshot is not named.
    assert models["step-5-preview"].default_reasoning_effort is None
    assert models["step-3-5-flash-2603"].reasoning_efforts is None


def test_stepfun_fixture_parse(tmp_path: Path) -> None:
    content = Path("tests/fixtures/stepfun/details.md").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://platform.stepfun.com/docs/zh/guides/pricing/details.md",
        content=content,
        retrieved_at=datetime.now(UTC),
    )

    provider = StepFunPlugin().parse([document], _context(tmp_path))

    turbo_vision = next(model for model in provider.models if model.id == "step-1o-turbo-vision")
    assert turbo_vision.name == "step-1o-turbo-vision"
    assert turbo_vision.currency == "CNY"
    assert turbo_vision.prices.input is not None
    assert turbo_vision.prices.input.price == Decimal("2.5")
    assert turbo_vision.prices.cache_read is not None
    assert turbo_vision.prices.cache_read.price == Decimal("0.5")
    assert turbo_vision.prices.output is not None
    assert turbo_vision.prices.output.price == 8

    flash_37 = next(model for model in provider.models if model.id == "step-3-7-flash")
    assert flash_37.prices.input is not None
    assert flash_37.prices.input.price == Decimal("1.35")
    assert flash_37.prices.cache_read is not None
    assert flash_37.prices.cache_read.price == Decimal("0.27")
    assert flash_37.prices.output is not None
    assert flash_37.prices.output.price == Decimal("8.1")

    preview = next(model for model in provider.models if model.id == "step-5-preview")
    assert preview.prices.input is not None
    assert preview.prices.input.price == 7
    assert preview.prices.cache_read is not None
    assert preview.prices.cache_read.price == Decimal("0.70")
    assert preview.prices.output is not None
    assert preview.prices.output.price == 20

    flash = next(model for model in provider.models if model.id == "step-3-5-flash")
    assert flash.prices.input is not None
    assert flash.prices.input.price == Decimal("0.7")
    assert flash.prices.cache_read is not None
    assert flash.prices.cache_read.price == Decimal("0.14")
    assert flash.prices.output is not None
    assert flash.prices.output.price == Decimal("2.1")

    audio = next(model for model in provider.models if model.id == "step-1o-audio")
    assert audio.prices.input is not None
    assert audio.prices.input.price == 25
    assert audio.prices.cache_read is not None
    assert audio.prices.cache_read.price == 5
    assert audio.prices.output is not None
    assert audio.prices.output.price == 60

    model_ids = {model.id for model in provider.models}
    assert "step-audio-r1-1" not in model_ids
    # Speech synthesis, recognition and image models bill per character, hour or
    # image, so only the token-priced tables are exported.
    assert "step-tts-2" not in model_ids
    assert "step-asr" not in model_ids
    assert "step-1x-medium" not in model_ids


def test_siliconflow_fixture_parse(tmp_path: Path) -> None:
    content = Path("tests/fixtures/siliconflow/pricing.html").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://siliconflow.cn/pricing",
        content=content,
        retrieved_at=datetime.now(UTC),
    )

    provider = SiliconFlowPlugin().parse([document], _context(tmp_path))

    # Flat model.
    glm52 = next(model for model in provider.models if model.name == "zai-org/GLM-5.2")
    assert glm52.id == "zai-org-glm-5-2"
    assert glm52.currency == "CNY"
    assert glm52.prices.input is not None
    assert glm52.prices.input.type == "flat"
    assert glm52.prices.input.price == Decimal("8")
    assert glm52.prices.output is not None
    assert glm52.prices.output.price == Decimal("28")
    assert glm52.prices.cache_read is not None
    assert glm52.prices.cache_read.price == Decimal("2")

    # Free model ("免费") prices its listed kinds at 0.
    hunyuan = next(model for model in provider.models if model.name == "tencent/Hunyuan-MT-7B")
    assert hunyuan.prices.input is not None
    assert hunyuan.prices.input.price == 0
    assert hunyuan.prices.output is not None
    assert hunyuan.prices.output.price == 0

    # Token-range tiered model.
    qwen35 = next(model for model in provider.models if model.name == "Qwen/Qwen3.5-9B")
    assert qwen35.prices.input is not None
    assert qwen35.prices.input.type == "tiered"
    assert [tier.min_input_tokens for tier in qwen35.prices.input.tiers] == [0, 128000]
    assert [tier.price for tier in qwen35.prices.input.tiers] == [Decimal("0.50"), Decimal("1.50")]
    assert [tier.price for tier in qwen35.prices.output.tiers] == [Decimal("4.00"), Decimal("12.00")]

    # Model with no cache price (dash) leaves cache_read unset.
    qwen38 = next(model for model in provider.models if model.name == "Qwen/Qwen3.8-27B")
    assert qwen38.prices.cache_read is None

    # Time-of-day (peak/off-peak) priced models cannot be token-tiered and are skipped.
    model_names = {model.name for model in provider.models}
    assert "deepseek-ai/DeepSeek-V4.1-Flash" not in model_names
    assert "deepseek-ai/DeepSeek-V4-Flash" not in model_names
    assert "tencent/Hunyuan-MT-7B" in model_names

    # Context windows come from the model catalog embedded in the page payload.
    assert glm52.limits.context_tokens == 1048576
    assert qwen35.limits.context_tokens == 262144
    assert glm52.input_modalities is None
    # The catalog reports contextLen 0 for models without a published window.
    ocr = next(model for model in provider.models if model.name == "PaddlePaddle/PaddleOCR-VL-1.5")
    assert ocr.limits.context_tokens is None

def test_minimax_fixture_parse_text_models_only(tmp_path: Path) -> None:
    content = Path("tests/fixtures/minimax/pricing-overview.md").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://platform.minimaxi.com/docs/pricing/overview.md",
        content=content,
        retrieved_at=datetime.now(UTC),
    )

    provider = MinimaxPlugin().parse([document], _context(tmp_path))

    m4 = next(model for model in provider.models if model.id == "minimax-m4")
    assert m4.name == "MiniMax-M4"
    assert m4.prices.input is not None
    assert m4.prices.input.type == "flat"
    assert m4.prices.input.price == Decimal("5.00")
    assert m4.prices.output is not None
    assert m4.prices.output.price == Decimal("20.00")
    assert m4.prices.cache_read is not None
    assert m4.prices.cache_read.price == Decimal("0.30")

    flash = next(model for model in provider.models if model.id == "minimax-m3-1-flash")
    assert flash.name == "MiniMax-M3.1-Flash"
    assert flash.currency == "CNY"
    assert flash.prices.input is not None
    assert flash.prices.input.type == "flat"
    assert flash.prices.input.price == Decimal("1.00")
    assert flash.prices.output is not None
    assert flash.prices.output.price == Decimal("4.00")
    assert flash.prices.cache_read is not None
    assert flash.prices.cache_read.price == Decimal("0.10")

    # M3 is listed once per input-length band, so it exports as input-token tiers.
    m3 = next(model for model in provider.models if model.id == "minimax-m3")
    assert m3.name == "MiniMax-M3"
    assert m3.prices.input is not None
    assert m3.prices.input.type == "tiered"
    assert [(tier.min_input_tokens, tier.max_input_tokens) for tier in m3.prices.input.tiers] == [
        (0, 512000),
        (512001, None),
    ]
    assert [tier.price for tier in m3.prices.input.tiers] == [Decimal("2.10"), Decimal("4.20")]
    assert m3.prices.cache_read is not None
    assert [tier.price for tier in m3.prices.cache_read.tiers] == [Decimal("0.42"), Decimal("0.84")]
    assert m3.prices.output is not None
    assert [tier.price for tier in m3.prices.output.tiers] == [Decimal("8.40"), Decimal("16.80")]

    # Third-party models list peak and off-peak rows; only the peak (list) price
    # is exported, as a flat price rather than overlapping tiers.
    deepseek = next(model for model in provider.models if model.id == "deepseek-flash")
    assert deepseek.prices.input is not None
    assert deepseek.prices.input.type == "flat"
    assert deepseek.prices.input.price == Decimal("2.00")
    assert deepseek.prices.cache_read is not None
    assert deepseek.prices.cache_read.price == Decimal("0.04")

    model_ids = {model.id for model in provider.models}
    # Only the standard service tier is exported; the 1.5x priority service is skipped.
    assert model_ids == {
        "minimax-m4",
        "minimax-m4-highspeed",
        "minimax-internal-model",
        "minimax-m3-1-flash",
        "minimax-m3",
        "deepseek-flash",
    }
    assert "minimax-m2-7" not in model_ids
    assert "m2-her" not in model_ids
    assert "speech-2-8-hd" not in model_ids
    assert "minimax-hailuo-2-3-fast" not in model_ids
    assert "music-2-6" not in model_ids


def test_minimax_text_generation_context_windows(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://platform.minimaxi.com/docs/pricing/overview.md",
            content=Path("tests/fixtures/minimax/pricing-overview.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://platform.minimaxi.com/docs/guides/text-generation.md",
            content=Path("tests/fixtures/minimax/text-generation.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://platform.minimaxi.com/docs/guides/text-models-matrix.md",
            content=Path("tests/fixtures/minimax/text-models-matrix.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
    ]

    provider = MinimaxPlugin().parse(documents, _context(tmp_path))

    m3 = next(model for model in provider.models if model.id == "minimax-m3")
    assert m3.limits.context_tokens == 1000000
    assert m3.limits.max_output_tokens is None
    assert m3.input_modalities is None
    m4 = next(model for model in provider.models if model.id == "minimax-m4")
    assert m4.limits.context_tokens == 1000000
    assert m4.reasoning_efforts == ["low", "medium", "high", "xhigh", "max"]
    assert m4.default_reasoning_effort == "max"
    flash = next(model for model in provider.models if model.id == "minimax-m3-1-flash")
    assert flash.limits.context_tokens == 1000000
    assert flash.reasoning_efforts == ["low", "medium", "high", "xhigh", "max"]
    assert flash.default_reasoning_effort == "max"
    # A matrix row can name several models at once.
    highspeed = next(model for model in provider.models if model.id == "minimax-m4-highspeed")
    assert highspeed.reasoning_efforts == ["low", "medium", "high", "xhigh", "max"]
    # M3 can toggle thinking but does not accept effort levels.
    assert m3.reasoning_efforts == []
    assert m3.default_reasoning_effort is None
    # Third-party models have their own default.
    deepseek = next(model for model in provider.models if model.id == "deepseek-flash")
    assert deepseek.reasoning_efforts == ["low", "medium", "high", "xhigh", "max"]
    assert deepseek.default_reasoning_effort == "high"


def test_zenmux_fixture_parse_prefixes_and_tiers(tmp_path: Path) -> None:
    content = Path("tests/fixtures/zenmux/listByFilter.json").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://zenmux.ai/api/frontend/model/listByFilter",
        content=content,
        retrieved_at=datetime.now(UTC),
        content_type="application/json",
    )

    provider = ZenMuxPlugin().parse([document], _context(tmp_path))

    gpt51 = next(model for model in provider.models if model.id == "gpt-5-1")
    assert gpt51.name == "gpt-5.1"
    assert gpt51.currency == "USD"
    assert gpt51.metadata["source_slug"] == "openai/gpt-5.1"
    assert gpt51.prices.input is not None
    assert gpt51.prices.input.type == "flat"
    assert gpt51.prices.input.price == Decimal("1.25")
    assert gpt51.prices.output is not None
    assert gpt51.prices.output.price == 10
    assert gpt51.prices.cache_read is not None
    assert gpt51.prices.cache_read.price == Decimal("0.125")
    assert gpt51.limits.context_tokens == 400000
    assert gpt51.limits.max_output_tokens == 128000
    # ZenMux lists document input as "file", exported as the PDF modality.
    assert gpt51.input_modalities == ["text", "image", "pdf"]

    glm45 = next(model for model in provider.models if model.id == "glm-4-5")
    assert glm45.name == "glm-4.5"
    assert glm45.prices.input is not None
    assert glm45.prices.input.type == "tiered"
    assert glm45.prices.input.basis == "input_output_tokens"
    assert [tier.price for tier in glm45.prices.input.tiers] == [
        Decimal("0.2911"),
        Decimal("0.4367"),
        Decimal("0.5823"),
    ]
    assert glm45.prices.input.tiers[0].min_input_tokens == 0
    assert glm45.prices.input.tiers[0].max_input_tokens == 31999
    assert glm45.prices.input.tiers[0].min_output_tokens == 0
    assert glm45.prices.input.tiers[0].max_output_tokens == 199
    assert glm45.prices.input.tiers[1].min_output_tokens == 200
    assert glm45.prices.input.tiers[1].max_output_tokens is None
    assert glm45.prices.input.tiers[2].min_input_tokens == 32000
    assert glm45.prices.output is not None
    assert glm45.prices.output.type == "tiered"
    assert [tier.price for tier in glm45.prices.output.tiers] == [
        Decimal("1.1645"),
        Decimal("2.038"),
        Decimal("2.3291"),
    ]

    opus5 = next(model for model in provider.models if model.id == "claude-opus-5")
    assert opus5.prices.input.price == Decimal("5")
    assert opus5.prices.output.price == Decimal("25")
    assert opus5.prices.cache_read.price == Decimal("0.5")
    assert opus5.prices.cache_write.price == Decimal("6.25")
    assert opus5.prices.cache_write_long.price == Decimal("10")

    sonnet5 = next(model for model in provider.models if model.id == "claude-sonnet-5")
    assert sonnet5.prices.cache_write.price == Decimal("2.5")
    assert sonnet5.prices.cache_write_long.price == Decimal("4")

    hy3 = next(model for model in provider.models if model.id == "hy3")
    assert hy3.name == "hy3"
    assert hy3.prices.input is not None
    assert hy3.prices.input.type == "flat"
    assert hy3.prices.input.price == Decimal("0.147")
    assert hy3.prices.output is not None
    assert hy3.prices.output.price == Decimal("0.589")

    qwen = next(model for model in provider.models if model.id == "qwen3-6-plus")
    assert qwen.prices.cache_read is not None
    assert qwen.prices.cache_read.type == "tiered"
    assert qwen.prices.implicit_cache_read is not None
    assert qwen.prices.implicit_cache_read.type == "tiered"
    assert qwen.prices.cache_read.tiers[0].price == Decimal("0.05")
    assert qwen.prices.implicit_cache_read.tiers[0].price == Decimal("0.1")

    doubao_code = next(model for model in provider.models if model.id == "doubao-seed-code")
    assert doubao_code.prices.input is not None
    assert doubao_code.prices.input.type == "tiered"
    assert doubao_code.prices.input.tiers[0].max_input_tokens == 31999
    assert doubao_code.prices.input.tiers[1].min_input_tokens == 32000

    glm47 = next(model for model in provider.models if model.id == "glm-4-7")
    assert glm47.prices.output is not None
    assert glm47.prices.output.type == "tiered"
    assert glm47.prices.output.tiers[0].max_output_tokens == 199
    assert glm47.prices.output.tiers[1].min_output_tokens == 200


def test_zenmux_ignores_unsupported_pricing_dimensions(tmp_path: Path) -> None:
    content = (
        '{"success":true,"data":[{"slug":"deepseek/test-model",'
        '"name":"DeepSeek: Test Model","variable_pricings":['
        '{"feeItemCode":"prompt","feeRecords":[{"components":['
        '{"code":"chargeUnit","value":"millionTokens"},'
        '{"code":"promptKToken","value":"{\\"lowerLimit\\":0,\\"upperLimit\\":1000000}"}'
        '],"feeRate":1.0}]},'
        '{"feeItemCode":"completion","feeRecords":[{"components":['
        '{"code":"chargeUnit","value":"millionTokens"},'
        '{"code":"bizMinute","value":"{\\"lowerLimit\\":0,\\"upperLimit\\":60}"}'
        '],"feeRate":2.0}]}]}]}'
    )
    document = RawDocument(
        url="https://zenmux.ai/api/frontend/model/listByFilter",
        content=content,
        retrieved_at=datetime.now(UTC),
        content_type="application/json",
    )

    provider = ZenMuxPlugin().parse([document], _context(tmp_path))

    assert [model.id for model in provider.models] == ["test-model"]
    model = provider.models[0]
    assert model.prices.input is not None
    assert model.prices.output is None


def test_cursor_fixture_parse(tmp_path: Path) -> None:
    page = RawDocument(
        url="https://cursor.com/docs/models-and-pricing",
        content=Path("tests/fixtures/cursor/pricing.html").read_text(encoding="utf-8"),
        retrieved_at=datetime.now(UTC),
    )

    provider = CursorPlugin().parse([page], _context(tmp_path))

    assert provider.id == "cursor"
    model_ids = {model.id for model in provider.models}
    # The plan comparison table on the same page is not a model table.
    assert not {"free", "plus", "premium"} & model_ids

    composer = next(model for model in provider.models if model.id == "composer-2-5")
    assert composer.name == "Composer 2.5"
    assert composer.currency == "USD"
    assert composer.metadata["source_provider"] == "SpaceXSI"
    assert composer.metadata["source_section"] == "Included models"
    assert composer.metadata["us_data_residency"] is True
    assert composer.prices.input is not None
    assert composer.prices.input.price == Decimal("0.5")
    assert composer.prices.output is not None
    assert composer.prices.output.price == Decimal("2.5")
    assert composer.prices.cache_read is not None
    assert composer.prices.cache_read.price == Decimal("0.2")
    # "-" marks a price Cursor does not charge separately.
    assert composer.prices.cache_write is None
    # Cursor no longer publishes limits or image support; models.dev fills them.
    assert composer.limits.context_tokens is None
    assert composer.input_modalities is None

    grok_fast = next(model for model in provider.models if model.id == "grok-4-5-fast")
    assert grok_fast.name == "Grok 4.5 (Fast)"
    assert grok_fast.prices.input.price == Decimal("4")
    assert grok_fast.prices.output.price == Decimal("18")
    assert grok_fast.prices.cache_read.price == Decimal("1")

    gemini = next(model for model in provider.models if model.id == "gemini-3-1-pro")
    assert gemini.metadata["source_section"] == "Model pricing"
    assert gemini.metadata["us_data_residency"] is False

    opus = next(model for model in provider.models if model.id == "claude-opus-4-8")
    assert opus.metadata["source_section"] == "Older models"
    assert "us_data_residency" not in opus.metadata
    assert opus.prices.input.price == Decimal("5")
    assert opus.prices.cache_write.price == Decimal("6.25")
    assert opus.prices.cache_read.price == Decimal("0.5")
    assert opus.prices.output.price == Decimal("25")

    opus_fast = next(model for model in provider.models if model.id == "claude-opus-4-7-fast-mode")
    assert opus_fast.name == "Claude Opus 4.7 (fast mode)"
    assert opus_fast.prices.input.price == Decimal("30")
    assert opus_fast.prices.output.price == Decimal("150")


def test_cursor_free_price_is_unset(tmp_path: Path) -> None:
    page = RawDocument(
        url="https://cursor.com/docs/models-and-pricing",
        content=(
            "<h2>Model pricing</h2><table>"
            "<tr><th>Name</th><th>Provider</th><th>Input</th><th>Cache write</th>"
            "<th>Cache read</th><th>Output</th><th>US data residency</th></tr>"
            "<tr><td>Muse Ember 1.1</td><td>Meta</td><td>Free</td><td>-</td>"
            "<td>Free</td><td>Free</td><td>No</td></tr>"
            "</table>"
        ),
        retrieved_at=datetime.now(UTC),
    )

    provider = CursorPlugin().parse([page], _context(tmp_path))

    ember = provider.models[0]
    assert ember.id == "muse-ember-1-1"
    assert ember.prices.input is None
    assert ember.prices.cache_read is None
    assert ember.prices.output is None


def test_xai_fixture_parse(tmp_path: Path) -> None:
    document = RawDocument(
        url="https://docs.x.ai/developers/models.md",
        content=Path("tests/fixtures/xai/models.md").read_text(encoding="utf-8"),
        retrieved_at=datetime.now(UTC),
    )

    provider = XAIPlugin().parse([document], _context(tmp_path))

    assert provider.id == "xai"
    assert {model.id for model in provider.models} == {
        "grok-4-7",
        "grok-4-6",
        "grok-4-5",
        "grok-4-3",
        "grok-4-20-0309-reasoning",
        "grok-4-20-0309-non-reasoning",
        "grok-build-0-1",
        "grok-4-20-multi-agent-0309",
    }

    grok45 = next(model for model in provider.models if model.id == "grok-4-5")
    assert grok45.name == "grok-4.5"
    assert grok45.currency == "USD"
    assert grok45.prices.input is not None
    assert grok45.prices.input.type == "tiered"
    assert [tier.price for tier in grok45.prices.input.tiers] == [Decimal("2.00"), Decimal("4.00")]
    assert grok45.prices.input.tiers[0].min_input_tokens == 0
    assert grok45.prices.input.tiers[0].max_input_tokens == 199999
    assert grok45.prices.input.tiers[1].min_input_tokens == 200000
    assert grok45.prices.input.tiers[1].max_input_tokens is None
    assert grok45.prices.cache_read is not None
    assert [tier.price for tier in grok45.prices.cache_read.tiers] == [Decimal("0.30"), Decimal("0.60")]
    assert grok45.prices.output is not None
    assert [tier.price for tier in grok45.prices.output.tiers] == [Decimal("6.00"), Decimal("12.00")]

    grok_build = next(model for model in provider.models if model.id == "grok-build-0-1")
    assert [tier.price for tier in grok_build.prices.input.tiers] == [Decimal("1.00"), Decimal("2.00")]



def test_xai_model_pages_set_limits(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://docs.x.ai/developers/models.md",
            content=Path("tests/fixtures/xai/models.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        *(
            RawDocument(
                url=f"https://docs.x.ai/developers/models/{name}.md",
                content=Path(f"tests/fixtures/xai/models/{name}.md").read_text(encoding="utf-8"),
                retrieved_at=retrieved_at,
            )
            for name in ("grok-4.5", "grok-4.20-0309-reasoning")
        ),
    ]

    provider = XAIPlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    assert models["grok-4-5"].limits.context_tokens == 500000
    # "text, image → text": only the left side of the arrow is input.
    assert models["grok-4-5"].input_modalities == ["text", "image"]
    assert models["grok-4-20-0309-reasoning"].limits.context_tokens == 1000000
    # grok-build-0.1 has no model page, so it keeps no official limits.
    assert models["grok-build-0-1"].limits.context_tokens is None
    assert models["grok-build-0-1"].input_modalities is None
    assert models["grok-4-5"].reasoning_efforts == ["low", "medium", "high", "xhigh"]
    assert models["grok-4-5"].default_reasoning_effort == "high"
    # A reasoning model page without an efforts line leaves efforts unknown.
    assert models["grok-4-20-0309-reasoning"].reasoning_efforts is None
    assert models["grok-build-0-1"].reasoning_efforts is None


def test_xai_non_reasoning_model_page_has_no_efforts(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    page = (
        Path("tests/fixtures/xai/models/grok-4.20-0309-reasoning.md")
        .read_text(encoding="utf-8")
        .replace("`grok-4.20-0309-reasoning`", "`grok-4.20-0309-non-reasoning`")
        .replace("- **Reasoning:** Yes", "- **Reasoning:** No")
    )
    documents = [
        RawDocument(
            url="https://docs.x.ai/developers/models.md",
            content=Path("tests/fixtures/xai/models.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://docs.x.ai/developers/models/grok-4.20-0309-non-reasoning.md",
            content=page,
            retrieved_at=retrieved_at,
        ),
    ]

    provider = XAIPlugin().parse(documents, _context(tmp_path))
    model = next(model for model in provider.models if model.id == "grok-4-20-0309-non-reasoning")

    assert model.reasoning_efforts == []
    assert model.default_reasoning_effort is None

def test_google_fixture_parse(tmp_path: Path) -> None:
    document = RawDocument(
        url="https://ai.google.dev/gemini-api/docs/pricing.md.txt",
        content=Path("tests/fixtures/google/pricing.md").read_text(encoding="utf-8"),
        retrieved_at=datetime.now(UTC),
    )

    provider = GooglePlugin().parse([document], _context(tmp_path))

    assert provider.id == "google"
    assert provider.sources[0].retrieved_at == document.retrieved_at

    # Each model family section names its models as inline-code links; sections
    # without a Standard pricing table (Lyria, Gemma, the tools/agents pages)
    # must be skipped.
    model_ids = {model.id for model in provider.models}
    assert {"gemini-4-carbon", "gemini-helium", "gemini-4-hydrogen"} <= model_ids
    assert "lyria-3-clip-preview" not in model_ids
    assert "gemma-4" not in model_ids
    assert "pricing-for-tools" not in model_ids

    # Each tier is a table labelled by the line before it; only the Standard
    # table is read, not the Batch/Flex/Priority ones after it.
    helium = next(model for model in provider.models if model.id == "gemini-helium")
    assert helium.name == "Gemini Helium"
    assert helium.currency == "USD"
    assert helium.prices.input is not None
    assert helium.prices.input.price == Decimal("1.50")
    assert helium.prices.output is not None
    assert helium.prices.output.price == Decimal("7.50")
    assert helium.prices.cache_read is not None
    assert helium.prices.cache_read.price == Decimal("0.075")

    # Sections without tier labels use their single bare table.
    live = next(model for model in provider.models if model.id == "gemini-live-1")
    assert live.prices.input is not None
    assert live.prices.input.price == Decimal("0.75")

    # A section naming several models applies its table to all of them.
    assert "gemini-3.8-live-extended-thinking" in model_ids

    # Prompt-length tiers include a second row written without the trailing
    # "tokens" ("$15.00, prompts > 200k"); it must not be dropped.
    pro = next(model for model in provider.models if model.id == "gemini-3.1-pro-preview")
    assert pro.prices.input is not None
    assert pro.prices.input.type == "tiered"
    assert [tier.price for tier in pro.prices.input.tiers] == [Decimal("2.00"), Decimal("4.00")]
    assert [tier.max_input_tokens for tier in pro.prices.input.tiers] == [200000, None]
    assert pro.prices.output is not None
    assert [tier.price for tier in pro.prices.output.tiers] == [Decimal("12.00"), Decimal("18.00")]
    assert pro.prices.cache_read is not None
    assert [tier.price for tier in pro.prices.cache_read.tiers] == [Decimal("0.20"), Decimal("0.40")]

    # Audio-priced rows keep the token rate and drop the $/min equivalent.
    assert live.prices.output is not None
    assert live.prices.output.price == Decimal("4.50")
    assert live.prices.cache_read is not None
    assert live.prices.cache_read.price == Decimal("0.0375")

    # Image-output rows price per image, not per token, so no output price is
    # recorded for them.
    image = next(model for model in provider.models if model.id == "gemini-2.5-flash-image")
    assert image.prices.input is not None
    assert image.prices.input.price == Decimal("0.30")
    assert image.prices.output is None


def test_google_model_pages_set_limits(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://ai.google.dev/gemini-api/docs/pricing.md.txt",
            content=Path("tests/fixtures/google/pricing.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://ai.google.dev/gemini-api/docs/models.md.txt",
            content=Path("tests/fixtures/google/models.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        *(
            RawDocument(
                url=f"https://ai.google.dev/gemini-api/docs/models/{slug}.md.txt",
                content=Path(f"tests/fixtures/google/model-{slug}.md").read_text(encoding="utf-8"),
                retrieved_at=retrieved_at,
            )
            for slug in ("gemini-helium", "gemini-2.5-flash-lite")
        ),
    ]

    provider = GooglePlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    # Newer pages state a unified context window and a "Max output" whose first
    # figure is the default synchronous limit, not the long-decode one.
    helium = models["gemini-helium"]
    assert helium.limits.context_tokens == 1048576
    assert helium.limits.max_input_tokens is None
    assert helium.limits.max_output_tokens == 65536
    assert helium.input_modalities == ["text", "image", "video", "audio", "pdf"]

    # Older pages state separate input and output token limits.
    flash_lite = models["gemini-2.5-flash-lite"]
    assert flash_lite.limits.context_tokens is None
    assert flash_lite.limits.max_input_tokens == 1048576
    assert flash_lite.limits.max_output_tokens == 65536
    assert flash_lite.input_modalities == ["text", "image", "video", "audio", "pdf"]

    # Models without a fetched page keep empty capability data.
    assert models["gemini-4-carbon"].limits.context_tokens is None
    assert models["gemini-4-carbon"].input_modalities is None


def test_google_thinking_guide_sets_levels(tmp_path: Path) -> None:
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://ai.google.dev/gemini-api/docs/pricing.md.txt",
            content=Path("tests/fixtures/google/pricing.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
        RawDocument(
            url="https://ai.google.dev/gemini-api/docs/thinking.md.txt",
            content=Path("tests/fixtures/google/thinking.md").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
        ),
    ]

    provider = GooglePlugin().parse(documents, _context(tmp_path))
    models = {model.id: model for model in provider.models}

    # "On (high)" names the default level.
    assert models["gemini-4-hydrogen"].reasoning_efforts == ["low", "medium", "high", "xhigh"]
    assert models["gemini-4-hydrogen"].default_reasoning_effort == "high"
    # "Off" means thinking is off by default, so there is no default level.
    assert models["gemini-2.5-flash-lite"].reasoning_efforts == ["low", "medium", "high"]
    assert models["gemini-2.5-flash-lite"].default_reasoning_effort is None
    # Helium supports all five levels, including minimal and xhigh.
    assert models["gemini-helium"].reasoning_efforts == ["minimal", "low", "medium", "high", "xhigh"]
    assert models["gemini-helium"].default_reasoning_effort == "high"
    # Models missing from the table leave efforts unknown.
    assert models["gemini-live-1"].reasoning_efforts is None


def test_google_genie_inputs_drop_user_controls() -> None:
    flat = (
        "**Inputs** Text (`world_setup` and mid-session `input` steering), 16:9 Reference Image (`world_setup`), "
        "Keyboard and camera controls (`user_action`) **Output** Streaming Video"
    )

    assert google_input_modalities(flat) == ["text", "image"]


def test_google_streaming_audio_input_is_audio() -> None:
    flat = (
        "**Inputs** Streaming audio (raw 16-bit PCM, including 8 kHz and 16 kHz) "
        "**Output** Streaming text transcripts (interim and finalized)"
    )

    assert google_input_modalities(flat) == ["audio"]


def test_google_unknown_input_word_fails() -> None:
    with pytest.raises(ValueError):
        google_input_modalities("**Inputs** Text, Hologram **Output** Text")


def test_orcarouter_fixture_parse(tmp_path: Path) -> None:
    content = Path("tests/fixtures/orcarouter/pricing.json").read_text(encoding="utf-8")
    document = RawDocument(
        url="https://api.orcarouter.ai/api/pricing",
        content=content,
        retrieved_at=datetime.now(UTC),
        content_type="application/json",
    )

    provider = OrcaRouterPlugin().parse([document], _context(tmp_path))

    gpt = next(model for model in provider.models if model.id == "openai-gpt-5-mini")
    assert gpt.name == "OpenAI: GPT-5 Mini"
    assert gpt.prices.input is not None
    assert gpt.prices.input.price == Decimal("0.2")
    assert gpt.prices.output is not None
    assert gpt.prices.output.price == Decimal("1.6")
    assert gpt.prices.cache_read is not None
    assert gpt.prices.cache_read.price == Decimal("0.02")
    assert gpt.limits.context_tokens == 400000
    assert gpt.limits.max_output_tokens == 128000
    assert gpt.input_modalities == ["text", "image"]

    haiku = next(model for model in provider.models if model.id == "anthropic-claude-haiku-4-5")
    assert haiku.prices.input.price == Decimal("0.8")
    assert haiku.prices.output.price == Decimal("4")
    assert haiku.prices.cache_read is None

    assert {model.id for model in provider.models} == {
        "openai-gpt-5-mini",
        "anthropic-claude-haiku-4-5",
        "google-gemini-embedding-001",
    }
    assert provider.sources[0].retrieved_at == document.retrieved_at


def test_orcarouter_detail_document_follows_requested_url(tmp_path: Path) -> None:
    # OrcaRouter answers a request for the unprefixed slug with a payload that
    # names the canonical "openai/..." model. The document must stay attributed
    # to the row that requested it, otherwise that row silently falls back to
    # ratio-derived flat prices.
    pricing = Path("tests/fixtures/orcarouter/pricing.json").read_text(encoding="utf-8")
    pricing = pricing.replace(
        '"model_name": "openai/gpt-5-mini",',
        '"model_name": "gpt-5.6-luna",',
    ).replace(
        '"display_name": "OpenAI: GPT-5 Mini",',
        '"display_name": "gpt-5.6-luna",',
    )
    detail = Path("tests/fixtures/orcarouter/gpt-5.6-luna.json").read_text(encoding="utf-8")
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://api.orcarouter.ai/api/pricing",
            content=pricing,
            retrieved_at=retrieved_at,
            content_type="application/json",
        ),
        RawDocument(
            url="https://www.orcarouter.ai/api/public/models/gpt-5.6-luna",
            content=detail,
            retrieved_at=retrieved_at,
            content_type="application/json",
        ),
    ]

    provider = OrcaRouterPlugin().parse(documents, _context(tmp_path))
    model = next(model for model in provider.models if model.id == "gpt-5-6-luna")
    assert model.prices.input.type == "tiered"
    assert [tier.price for tier in model.prices.input.tiers] == [Decimal("0.2"), Decimal("0.4")]
    # The detail payload's limits replace the list row's 400K / 128K values.
    assert model.limits.context_tokens == 1050000
    assert model.limits.max_output_tokens == 128000
    assert model.input_modalities == ["text", "image"]


def test_orcarouter_tiered_detail_parse(tmp_path: Path) -> None:
    pricing = Path("tests/fixtures/orcarouter/pricing.json").read_text(encoding="utf-8")
    pricing = pricing.replace(
        '"model_name": "openai/gpt-5-mini",',
        '"model_name": "openai/gpt-5.6-luna",',
    ).replace(
        '"display_name": "OpenAI: GPT-5 Mini",',
        '"display_name": "OpenAI: GPT-5.6 Luna",',
    )
    detail = Path("tests/fixtures/orcarouter/gpt-5.6-luna.json").read_text(encoding="utf-8")
    retrieved_at = datetime.now(UTC)
    documents = [
        RawDocument(
            url="https://api.orcarouter.ai/api/pricing",
            content=pricing,
            retrieved_at=retrieved_at,
            content_type="application/json",
        ),
        RawDocument(
            url="https://www.orcarouter.ai/api/public/models/openai/gpt-5.6-luna",
            content=detail,
            retrieved_at=retrieved_at,
            content_type="application/json",
        ),
    ]

    provider = OrcaRouterPlugin().parse(documents, _context(tmp_path))
    model = next(model for model in provider.models if model.id == "openai-gpt-5-6-luna")
    assert model.prices.input.type == "tiered"
    assert [tier.price for tier in model.prices.input.tiers] == [Decimal("0.2"), Decimal("0.4")]
    assert model.prices.input.tiers[0].max_input_tokens == 271999
    assert model.prices.input.tiers[1].min_input_tokens == 272000
    assert model.prices.output.type == "tiered"
    assert model.prices.cache_read.type == "tiered"
    assert model.prices.cache_write.type == "tiered"


def _qwencloud_documents() -> list[RawDocument]:
    retrieved_at = datetime.now(UTC)
    return [
        RawDocument(
            url="https://cn-beijing-cs-data.qwencloud.com/data/api.json",
            content=Path(f"tests/fixtures/qwencloud/models-page-{page}.json").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
            content_type="application/json",
        )
        for page in (1, 2)
    ]


def test_qwencloud_fixture_parse(tmp_path: Path) -> None:
    provider = QwenCloudPlugin().parse(_qwencloud_documents(), _context(tmp_path))
    models = {model.id: model for model in provider.models}

    # Flat model with implicit and explicit cache prices.
    max4 = models["qwen4-max"]
    assert max4.name == "Qwen4-Max"
    assert max4.currency == "USD"
    assert max4.prices.input.type == "flat"
    assert max4.prices.input.price == Decimal("1.413")
    assert max4.prices.output.price == Decimal("4.24")
    assert max4.prices.implicit_cache_read.price == Decimal("0.071")
    assert max4.prices.cache_read.price == Decimal("0.071")
    assert max4.prices.cache_write.price == Decimal("1.767")
    assert max4.prices.cache_write_long.price == Decimal("2.827")
    assert max4.limits.context_tokens == 1000000
    assert max4.limits.max_input_tokens == 991808
    assert max4.limits.max_output_tokens == 131072
    assert max4.input_modalities == ["text", "image", "video"]
    assert max4.metadata["source_group"] == "group-qwen4-max"

    # Input-length tiers: the range start is exclusive.
    flash = models["qwen3-7-flash"]
    assert flash.prices.input.type == "tiered"
    assert [(tier.min_input_tokens, tier.max_input_tokens) for tier in flash.prices.input.tiers] == [
        (0, 32768),
        (32769, 262144),
        (262145, 1000000),
    ]

    # A discounted model is exported at list price times discount.
    plus = models["qwen3-7-plus"]
    assert [tier.price for tier in plus.prices.input.tiers] == [Decimal("0.2208"), Decimal("0.6608")]

    # Peak and off-peak bands: only the peak price is kept.
    deepseek = models["deepseek-v4-1-flash"]
    assert deepseek.prices.input.price == Decimal("0.283")
    assert deepseek.prices.output.price == Decimal("1.131")

    # Omni models bill text traffic under their own price types.
    omni = models["qwen3-8-omni-flash"]
    assert omni.prices.input.price == Decimal("0.113")
    assert omni.prices.implicit_cache_read.price == Decimal("0.014")
    assert omni.input_modalities == ["text", "image", "video", "audio"]

    # Image, video, speech and embedding models have no text-token price.
    assert "wan2-7-i2v" not in models
    assert "text-embedding-v4" not in models
    assert "qwen3-omni-flash" not in models


def test_qwencloud_rejects_failed_gateway_response(tmp_path: Path) -> None:
    document = RawDocument(
        url="https://cn-beijing-cs-data.qwencloud.com/data/api.json",
        content=json.dumps(
            {
                "code": "200",
                "data": {
                    "DataV2": {"data": {"success": False, "message": "page_size exceeded"}},
                    "success": True,
                },
            }
        ),
        retrieved_at=datetime.now(UTC),
    )

    with pytest.raises(ValueError, match="page_size exceeded"):
        QwenCloudPlugin().parse([document], _context(tmp_path))


def _bailian_documents() -> list[RawDocument]:
    retrieved_at = datetime.now(UTC)
    return [
        RawDocument(
            url="https://bailian-cs.console.aliyun.com/data/api.json",
            content=Path(f"tests/fixtures/bailian/models-page-{page}.json").read_text(encoding="utf-8"),
            retrieved_at=retrieved_at,
            content_type="application/json",
        )
        for page in (1, 2, 3)
    ]


def test_bailian_fixture_parse(tmp_path: Path) -> None:
    provider = BailianPlugin().parse(_bailian_documents(), _context(tmp_path))
    models = {model.id: model for model in provider.models}

    # Same gateway as Qwen Cloud, priced in CNY with Chinese price labels.
    max4 = models["qwen4-max"]
    assert max4.currency == "CNY"
    assert max4.prices.input.price == Decimal("10")
    assert max4.prices.input.source_text == "输入: 10 CNY / 1M tokens"
    assert max4.prices.output.price == Decimal("30")
    assert max4.prices.implicit_cache_read.price == Decimal("0.5")
    assert max4.prices.cache_read.price == Decimal("0.5")
    assert max4.prices.cache_write.price == Decimal("12.5")
    assert max4.prices.cache_write_long.price == Decimal("20")
    assert max4.limits.context_tokens == 1000000
    assert max4.input_modalities == ["text", "image", "video"]

    # Discounted input-length tiers.
    plus = models["qwen3-7-plus"]
    assert [(tier.min_input_tokens, tier.max_input_tokens) for tier in plus.prices.input.tiers] == [
        (0, 262144),
        (262145, 1000000),
    ]
    assert [tier.price for tier in plus.prices.input.tiers] == [Decimal("1.6"), Decimal("4.8")]

    # Only the peak band of time-of-day pricing is kept.
    deepseek = models["deepseek-v4-1-flash"]
    assert deepseek.prices.input.price == Decimal("2")
    assert deepseek.prices.output.price == Decimal("8")

    omni = models["qwen3-8-omni-flash"]
    assert omni.prices.input.price == Decimal("0.8")
    assert omni.input_modalities == ["text", "image", "video", "audio"]

    assert "wan2-7-i2v" not in models
    assert "text-embedding-v4" not in models
