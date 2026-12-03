from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation
from datetime import UTC, datetime

from models_pricing.core.schema import MODALITIES, REASONING_EFFORTS, Modality, ReasoningEffort

SYMBOL_CURRENCIES = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
}


def normalize_model_id(name: str) -> str:
    value = name.strip().lower()
    value = value.replace(".", "-")
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def normalize_currency(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if value in SYMBOL_CURRENCIES:
        return SYMBOL_CURRENCIES[value]
    if len(value) == 3 and value.isalpha():
        return value.upper()
    return None


def parse_amount(value: str) -> Decimal:
    cleaned = value.strip().replace(",", "")
    cleaned = re.sub(r"^(USD|EUR|GBP|JPY|AUD|CAD|CHF|CNY)\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"^[\$€£¥]\s*", "", cleaned)
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    if not match:
        raise ValueError(f"could not parse amount from {value!r}")
    try:
        return Decimal(match.group(0))
    except InvalidOperation as exc:
        raise ValueError(f"could not parse amount from {value!r}") from exc


def normalize_price_per_1m_tokens(amount: Decimal, unit_text: str) -> Decimal:
    normalized = unit_text.lower().replace(",", "")
    if re.search(r"per\s*(1|one)?\s*m(?:illion)?\s*tokens?", normalized) or "/ 1m" in normalized:
        return amount
    if re.search(r"per\s*(1|one)?\s*k\s*tokens?", normalized) or "/ 1k" in normalized:
        return amount * Decimal("1000")
    if re.search(r"per\s*token", normalized):
        return amount * Decimal("1000000")
    return amount


def parse_token_count(text: str) -> int:
    # Docs write token limits as exact counts ("1,048,576") or abbreviations
    # ("200K", "1.5M"); K and M are decimal multipliers, not powers of 1024.
    match = re.fullmatch(
        r"(?P<amount>\d[\d,]*(?:\.\d+)?)\s*(?P<scale>[kKmM])?(?:\s*tokens?)?",
        text.strip(),
    )
    if not match:
        raise ValueError(f"could not parse token count from {text!r}")
    amount = Decimal(match.group("amount").replace(",", ""))
    scale = match.group("scale")
    if scale is not None:
        amount *= 1_000 if scale.lower() == "k" else 1_000_000
    if amount != amount.to_integral():
        raise ValueError(f"token count is not an integer: {text!r}")
    return int(amount)


def optional_token_count(value: object) -> int | None:
    # JSON catalogs report an unpublished limit as null or 0.
    if value is None or value == 0:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"invalid token count {value!r}")
    return value


def modality_list(values: Iterable[Modality]) -> list[Modality]:
    return sorted(set(values), key=MODALITIES.index)


def map_modalities(values: Iterable[str], vocabulary: Mapping[str, Modality]) -> list[Modality]:
    # Each source words modalities differently; an unmapped word means the
    # source changed and the mapping must be reviewed, so it is an error.
    mapped: list[Modality] = []
    for value in values:
        if value not in vocabulary:
            raise ValueError(f"unknown input modality {value!r}")
        mapped.append(vocabulary[value])
    return modality_list(mapped)


def parse_reasoning_efforts(values: Iterable[str]) -> list[ReasoningEffort]:
    efforts = list(values)
    for value in efforts:
        if value not in REASONING_EFFORTS:
            raise ValueError(f"unknown reasoning effort {value!r}")
    if len(set(efforts)) != len(efforts):
        raise ValueError(f"duplicate reasoning efforts in {efforts!r}")
    return sorted(efforts, key=REASONING_EFFORTS.index)


def decimal_to_json_number(value: object) -> object:
    if isinstance(value, Decimal):
        normalized = value.normalize()
        if normalized == normalized.to_integral():
            return int(normalized)
        return float(format(normalized, "f"))
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, dict):
        return {key: decimal_to_json_number(item) for key, item in value.items()}
    if isinstance(value, list):
        return [decimal_to_json_number(item) for item in value]
    return value
