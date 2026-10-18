from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from typer.testing import CliRunner

from models_pricing.core.export import export_to_json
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

    assert data["schema_version"] == "1.0"

    provider = data["providers"][0]
    assert sorted(provider.keys()) == ["id", "models", "name"]
    model = provider["models"][0]
    assert sorted(model.keys()) == ["aliases", "currency", "id", "name", "prices", "unit"]
    assert sorted(model["prices"].keys()) == ["input"]
    assert sorted(model["prices"]["input"].keys()) == ["price", "type"]

    assert data["providers"][0]["models"][0]["prices"]["input"]["price"] == 0.25

