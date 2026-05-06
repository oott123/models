from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from datetime import UTC, datetime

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
