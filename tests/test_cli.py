from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from typer.testing import CliRunner

from models_pricing.core.export import export_to_json
from models_pricing.core.fetch import RawDocument
from models_pricing.core.models_dev import ModelsDevCatalog, ModelsDevLoadResult, ModelsDevStatus
from models_pricing.core.schema import FlatPrice, ModelPricing, PriceSet, PricingExport, ProviderPricing
from models_pricing.cli import app


def test_list_providers_json() -> None:
    result = CliRunner().invoke(app, ["list-providers", "--json"])

    assert result.exit_code == 0
    providers = json.loads(result.stdout)
    assert [provider["id"] for provider in providers] == [
        "openai",
        "anthropic",
        "kimi",
        "zhipu",
        "xiaomi",
        "stepfun",
        "minimax",
        "siliconflow",
        "deepseek",
        "zenmux",
        "orcarouter",
        "vercel",
        "cursor",
        "xai",
        "google",
        "qwencloud",
        "bailian",
    ]


def test_export_decimal_prices_are_json_numbers() -> None:
    now = datetime.now(UTC)
    payload = PricingExport(
        generated_at=now,
        providers=[
            ProviderPricing(
                id="test",
                name="Test",
                homepage="https://example.com",
                sources=[],
                models=[
                    ModelPricing(
                        id="test-model",
                        name="Test Model",
                        aliases=[],
                        currency="USD",
                        prices=PriceSet(
                            input=FlatPrice(
                                price=Decimal("0.25"),
                                source_url="https://example.com",
                                source_retrieved_at=now,
                                source_effective_date=None,
                                source_text="$0.25 / 1M tokens",
                            )
                        ),
                        metadata={},
                    )
                ],
            )
        ],
    )

    data = json.loads(export_to_json(payload))

    assert data["schema_version"] == "1.2"

    provider = data["providers"][0]
    assert sorted(provider.keys()) == ["id", "models", "name"]
    model = provider["models"][0]
    assert sorted(model.keys()) == [
        "aliases",
        "currency",
        "default_reasoning_effort",
        "id",
        "input_modalities",
        "limits",
        "name",
        "prices",
        "reasoning_efforts",
        "unit",
    ]
    assert model["limits"] == {}
    assert model["input_modalities"] is None
    assert model["reasoning_efforts"] is None
    assert model["default_reasoning_effort"] is None
    assert sorted(model["prices"].keys()) == ["input"]
    assert sorted(model["prices"]["input"].keys()) == ["price", "type"]

    assert data["providers"][0]["models"][0]["prices"]["input"]["price"] == 0.25



class _FakePlugin:
    provider_id = "fake"
    provider_name = "Fake"
    homepage = "https://example.com"
    models_dev_providers = ("openai",)
    sources: list = []

    def fetch(self, context):
        return []

    def parse(self, documents, context):
        return ProviderPricing(
            id=self.provider_id,
            name=self.provider_name,
            homepage=self.homepage,
            sources=[],
            models=[ModelPricing(id="gpt-x", name="GPT X", currency="USD", prices=PriceSet())],
        )


def _models_dev_catalog() -> ModelsDevCatalog:
    payload = {
        "openai": {
            "models": {
                "gpt-x": {
                    "id": "gpt-x",
                    "limit": {"context": 400000, "output": 128000},
                    "modalities": {"input": ["text", "image"], "output": ["text"]},
                    "reasoning": True,
                    "reasoning_options": [{"type": "effort", "values": ["low", "medium", "high"]}],
                }
            }
        }
    }
    return ModelsDevCatalog.from_document(
        RawDocument(url="https://models.dev/api.json", content=json.dumps(payload), retrieved_at=datetime.now(UTC)),
        {"openai"},
    )


def test_export_fills_limits_from_models_dev(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("models_pricing.cli.select_plugins", lambda provider_ids: [_FakePlugin()])
    monkeypatch.setattr(
        "models_pricing.cli.load_models_dev",
        lambda context, provider_ids: ModelsDevLoadResult(ModelsDevStatus.SUCCESS, catalog=_models_dev_catalog()),
    )

    result = CliRunner().invoke(app, ["export", "--cache-dir", str(tmp_path)])

    assert result.exit_code == 0
    assert "models-dev: success" in result.stderr
    model = json.loads(result.stdout)["providers"][0]["models"][0]
    assert model["limits"] == {"context_tokens": 400000, "max_output_tokens": 128000}
    assert model["input_modalities"] == ["text", "image"]
    assert model["reasoning_efforts"] == ["low", "medium", "high"]
    assert model["default_reasoning_effort"] is None


def test_export_strict_fails_when_models_dev_fails(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("models_pricing.cli.select_plugins", lambda provider_ids: [_FakePlugin()])
    monkeypatch.setattr(
        "models_pricing.cli.load_models_dev",
        lambda context, provider_ids: ModelsDevLoadResult(ModelsDevStatus.FAILED_FETCH, error="offline"),
    )

    lenient = CliRunner().invoke(app, ["export", "--cache-dir", str(tmp_path)])
    strict = CliRunner().invoke(app, ["export", "--strict", "--cache-dir", str(tmp_path)])

    assert lenient.exit_code == 0
    assert "models-dev: failed_fetch: offline" in lenient.stderr
    assert json.loads(lenient.stdout)["providers"][0]["models"][0]["limits"] == {}
    assert strict.exit_code == 1
