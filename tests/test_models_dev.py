from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from models_pricing.core.fetch import RawDocument
from models_pricing.core.models_dev import ModelsDevCatalog, catalog_provider_ids, enrich_provider
from models_pricing.core.plugin import builtin_plugins
from models_pricing.core.schema import ModelLimits, ModelPricing, PriceSet, ProviderPricing


def _document(payload: dict[str, object]) -> RawDocument:
    return RawDocument(url="https://models.dev/api.json", content=json.dumps(payload), retrieved_at=datetime.now(UTC))


def _catalog(payload: dict[str, object]) -> ModelsDevCatalog:
    return ModelsDevCatalog.from_document(_document(payload), payload.keys())


def _model(model_id: str, **fields: object) -> ModelPricing:
    return ModelPricing(id=model_id, name=model_id, currency="USD", prices=PriceSet(), **fields)


def _entry(model_id: str, context: int, output: int, inputs: list[str], **limit: int) -> dict[str, object]:
    return {
        "id": model_id,
        "limit": {"context": context, "output": output, **limit},
        "modalities": {"input": inputs, "output": ["text"]},
    }


_CATALOG = {
    "vercel": {"models": {"anthropic/claude-x-1": _entry("anthropic/claude-x-1", 300000, 30000, ["text"])}},
    "anthropic": {"models": {"claude-x-1": _entry("claude-x-1", 200000, 64000, ["text", "image", "pdf"])}},
    "deepseek": {"models": {"deepseek-chat": _entry("deepseek-chat", 128000, 8000, ["text"])}},
    "openai": {
        "models": {
            "gpt-x": _entry("gpt-x", 400000, 128000, ["image", "text"], input=272000),
            "shared-model": _entry("shared-model", 1000, 100, ["text"]),
        }
    },
    "google": {"models": {"shared-model": _entry("shared-model", 2000, 200, ["text"])}},
}


def test_lookup_prefers_same_provider_entry() -> None:
    entry = _catalog(_CATALOG).lookup(_model("anthropic/claude-x-1"), ("vercel",))

    assert entry is not None
    assert entry.context_tokens == 300000


def test_lookup_strips_vendor_prefix_to_find_origin_entry() -> None:
    entry = _catalog(_CATALOG).lookup(_model("anthropic-claude-x-1"), ("orcarouter",))

    assert entry is not None
    assert entry.context_tokens == 200000
    assert entry.input_modalities == ["text", "image", "pdf"]


def test_lookup_falls_back_to_full_id_when_prefix_is_part_of_name() -> None:
    # "deepseek-chat" starts with the "deepseek" vendor prefix, but the bare
    # "chat" is not a model; the full id is found in the origin catalog.
    entry = _catalog(_CATALOG).lookup(_model("deepseek-chat"), ())

    assert entry is not None
    assert entry.max_output_tokens == 8000


def test_lookup_matches_origin_catalog_by_bare_id_and_alias() -> None:
    catalog = _catalog(_CATALOG)

    assert catalog.lookup(_model("claude-x-1"), ()) is not None
    assert catalog.lookup(_model("claude-x-1-cursor", aliases=["claude-x-1"]), ()) is not None


def test_lookup_rejects_bare_id_found_under_several_vendors() -> None:
    assert _catalog(_CATALOG).lookup(_model("shared-model"), ()) is None


def test_enrich_fills_only_missing_fields() -> None:
    provider = ProviderPricing(
        id="openai",
        name="OpenAI",
        homepage="https://openai.com",
        sources=[],
        models=[
            _model("gpt-x", limits=ModelLimits(context_tokens=1000000), input_modalities=["text"]),
            _model("unknown-model"),
        ],
    )

    enriched = enrich_provider(provider, _catalog(_CATALOG), ("openai",))

    gpt = enriched.models[0]
    assert gpt.limits == ModelLimits(context_tokens=1000000, max_input_tokens=272000, max_output_tokens=128000)
    assert gpt.input_modalities == ["text"]
    assert enriched.models[1].limits == ModelLimits()
    assert enriched.models[1].input_modalities is None


def test_zero_and_missing_limits_are_unpublished() -> None:
    catalog = _catalog({"openai": {"models": {"img": {"id": "img", "limit": {"context": 0, "output": 0}}}}})

    entry = catalog.lookup(_model("img"), ("openai",))

    assert entry is not None
    assert entry.context_tokens is None
    assert entry.max_input_tokens is None
    assert entry.max_output_tokens is None
    assert entry.input_modalities is None


def test_unknown_modality_is_rejected() -> None:
    with pytest.raises(ValueError):
        _catalog({"openai": {"models": {"m": _entry("m", 1000, 100, ["text", "hologram"])}}})


def test_fixture_catalog_parses_and_matches_real_models() -> None:
    catalog = ModelsDevCatalog.from_document(
        RawDocument(
            url="https://models.dev/api.json",
            content=Path("tests/fixtures/models_dev/api.json").read_text(encoding="utf-8"),
            retrieved_at=datetime.now(UTC),
        ),
        catalog_provider_ids(builtin_plugins()),
    )

    opus = catalog.lookup(_model("claude-opus-4-6"), ("anthropic",))
    assert opus is not None
    assert opus.context_tokens is not None
    assert opus.input_modalities is not None
    assert "image" in opus.input_modalities

    routed = catalog.lookup(_model("anthropic-claude-opus-4-6"), ())
    assert routed == opus

    assert opus.reasoning_efforts == ["low", "medium", "high", "max"]


def _reasoning_entry(model_id: str, **fields: object) -> dict[str, object]:
    return {"id": model_id, "limit": {"context": 1000, "output": 100}, **fields}


_REASONING_CATALOG = {
    "openai": {
        "models": {
            "plain": _reasoning_entry("plain", reasoning=False),
            "effort": _reasoning_entry(
                "effort",
                reasoning=True,
                reasoning_options=[{"type": "toggle"}, {"type": "effort", "values": ["high", "none", "low"]}],
            ),
            "budget": _reasoning_entry(
                "budget",
                reasoning=True,
                reasoning_options=[{"type": "toggle"}, {"type": "budget_tokens", "min": 1024}],
            ),
            "fixed": _reasoning_entry("fixed", reasoning=True, reasoning_options=[]),
            "unknown": _reasoning_entry("unknown"),
        }
    }
}


@pytest.mark.parametrize(
    ("model_id", "efforts"),
    [
        ("plain", []),
        ("effort", ["none", "low", "high"]),
        ("budget", []),
        ("fixed", []),
        ("unknown", None),
    ],
)
def test_reasoning_efforts_from_reasoning_options(model_id: str, efforts: list[str] | None) -> None:
    entry = _catalog(_REASONING_CATALOG).lookup(_model(model_id), ("openai",))

    assert entry is not None
    assert entry.reasoning_efforts == efforts


def test_enrich_fills_reasoning_efforts_only_when_unknown() -> None:
    provider = ProviderPricing(
        id="openai",
        name="OpenAI",
        homepage="https://openai.com",
        sources=[],
        models=[
            _model("effort"),
            _model("budget", reasoning_efforts=["low", "high"], default_reasoning_effort="high"),
            _model("plain", reasoning_efforts=[]),
        ],
    )
    catalog = _catalog(
        {
            "openai": {
                "models": {
                    **_REASONING_CATALOG["openai"]["models"],
                    "plain": _reasoning_entry(
                        "plain", reasoning=True, reasoning_options=[{"type": "effort", "values": ["low"]}]
                    ),
                }
            }
        }
    )

    effort, budget, plain = enrich_provider(provider, catalog, ("openai",)).models

    assert effort.reasoning_efforts == ["none", "low", "high"]
    assert effort.default_reasoning_effort is None
    assert budget.reasoning_efforts == ["low", "high"]
    assert budget.default_reasoning_effort == "high"
    assert plain.reasoning_efforts == []


@pytest.mark.parametrize(
    "options",
    [
        [{"type": "effort", "values": ["low", "default"]}],
        [{"type": "effort"}],
        [{"type": "temperature"}],
    ],
)
def test_invalid_reasoning_options_are_rejected(options: list[dict[str, object]]) -> None:
    with pytest.raises(ValueError):
        _catalog({"openai": {"models": {"m": _reasoning_entry("m", reasoning=True, reasoning_options=options)}}})


def test_only_requested_providers_are_parsed() -> None:
    payload = {
        "openai": {"models": {"m": _reasoning_entry("m", reasoning=True, reasoning_options=[])}},
        "groq": {
            "models": {
                "q": _reasoning_entry(
                    "q", reasoning=True, reasoning_options=[{"type": "effort", "values": ["none", "default"]}]
                )
            }
        },
    }

    catalog = ModelsDevCatalog.from_document(_document(payload), {"openai"})

    assert catalog.lookup(_model("m"), ("openai",)) is not None
    assert catalog.lookup(_model("q"), ("groq",)) is None


def test_missing_requested_provider_is_rejected() -> None:
    with pytest.raises(ValueError):
        ModelsDevCatalog.from_document(_document({"openai": {"models": {}}}), {"openai", "anthropic"})
