"""Domain constants and deterministic value normalization.

Canonical golden-set values are strings so that comparisons are exact and
serializable: amounts and percentages are 2-decimal strings, dates are ISO
YYYY-MM-DD, and currencies are ISO 4217 codes.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

FIELDS: list[str] = [
    "borrower_name",
    "facility_amount",
    "currency",
    "maturity_date",
    "interest_rate_margin",
    "governing_law",
    "financial_covenant_leverage_max",
]

FIELD_LABELS: dict[str, str] = {
    "borrower_name": "Borrower name",
    "facility_amount": "Facility amount",
    "currency": "Currency",
    "maturity_date": "Maturity date",
    "interest_rate_margin": "Interest rate margin",
    "governing_law": "Governing law",
    "financial_covenant_leverage_max": "Financial covenant leverage maximum",
}

FIELD_TYPES: dict[str, str] = {
    "borrower_name": "text",
    "facility_amount": "amount",
    "currency": "currency",
    "maturity_date": "date",
    "interest_rate_margin": "percent",
    "governing_law": "text",
    "financial_covenant_leverage_max": "multiple",
}

CURRENCY_ALIASES: dict[str, str] = {
    "USD": "USD",
    "US$": "USD",
    "$": "USD",
    "US DOLLARS": "USD",
    "U.S. DOLLARS": "USD",
    "EUR": "EUR",
    "€": "EUR",
    "EURO": "EUR",
    "EUROS": "EUR",
    "GBP": "GBP",
    "£": "GBP",
    "POUND STERLING": "GBP",
    "POUNDS STERLING": "GBP",
}

# The slash format is intentionally US-only. DD/MM/YYYY is ambiguous and is
# rejected by R5 rather than silently guessed.
DATE_FORMATS: tuple[str, ...] = (
    "%B %d, %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%d %b %Y",
    "%m/%d/%Y",
)


class NormalizationError(ValueError):
    """Raised when a raw value cannot be normalized deterministically."""


def _clean(raw: Any) -> str:
    if raw is None:
        return ""
    return " ".join(str(raw).strip().split())


def normalize_borrower_name(raw: str | None) -> str | None:
    text = _clean(raw)
    if not text:
        return None
    return text.rstrip(".")


def normalize_facility_amount(raw: str | None) -> str | None:
    text = _clean(raw)
    if not text:
        return None
    text = text.replace(",", "")
    text = text.replace(" ", "")
    text = text.replace("US$", "").replace("USD", "").replace("EUR", "")
    text = text.replace("GBP", "").replace("€", "").replace("£", "").replace("$", "")
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise NormalizationError(f"facility_amount is not numeric: {raw!r}") from exc
    if value < 0:
        raise NormalizationError("facility_amount cannot be negative")
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def normalize_currency(raw: str | None) -> str | None:
    text = _clean(raw)
    if not text:
        return None
    code = CURRENCY_ALIASES.get(text.upper())
    if code is None:
        raise NormalizationError(f"unsupported currency: {raw!r}")
    return code


def normalize_maturity_date(raw: str | None) -> str | None:
    text = _clean(raw)
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    for fmt in DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt).date()
            return parsed.isoformat()
        except ValueError:
            continue
    raise NormalizationError(f"unsupported or ambiguous date: {raw!r}")


def normalize_interest_rate_margin(raw: str | None) -> str | None:
    text = _clean(raw)
    if not text:
        return None
    text = text.replace("%", "")
    text = text.replace("per annum", "").replace("PER ANNUM", "").strip()
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise NormalizationError(f"interest_rate_margin is not numeric: {raw!r}") from exc
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def normalize_governing_law(raw: str | None) -> str | None:
    text = _clean(raw)
    if not text:
        return None
    text = text.rstrip(".")
    text = text.replace("the State of ", "").replace("State of ", "")
    text = text.replace("the Commonwealth of ", "").replace("Commonwealth of ", "")
    text = text.strip()
    return text or None


def normalize_leverage_max(raw: str | None) -> str | None:
    text = _clean(raw)
    if not text:
        return None
    text = text.lower()
    text = text.replace("times", "")
    text = text.replace(":1.00", "").replace("to 1.00", "").replace("to 1", "")
    text = text.replace("x", "").replace("×", "").strip()
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise NormalizationError(
            f"financial_covenant_leverage_max is not numeric: {raw!r}"
        ) from exc
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def normalize_field(field: str, raw: str | None) -> str | None:
    """Normalize one raw value. None means 'not stated / abstained'."""
    normalizers = {
        "borrower_name": normalize_borrower_name,
        "facility_amount": normalize_facility_amount,
        "currency": normalize_currency,
        "maturity_date": normalize_maturity_date,
        "interest_rate_margin": normalize_interest_rate_margin,
        "governing_law": normalize_governing_law,
        "financial_covenant_leverage_max": normalize_leverage_max,
    }
    if field not in normalizers:
        raise NormalizationError(f"unknown field: {field}")
    return normalizers[field](raw)


def format_field_value(field: str, normalized: str | None, raw: str | None = None) -> str:
    """Human-friendly rendering for UI/CLI."""
    if normalized is None:
        if raw:
            return f"{raw} (not normalized)"
        return "Not stated"
    if field == "facility_amount":
        try:
            return f"{Decimal(normalized):,.2f}"
        except InvalidOperation:
            return normalized
    if field == "interest_rate_margin":
        return f"{normalized}%"
    if field == "financial_covenant_leverage_max":
        return f"{normalized}x"
    return normalized
