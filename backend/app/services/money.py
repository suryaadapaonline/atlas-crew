"""Deterministic minor-unit integer money helpers and currency conversion."""

from decimal import ROUND_HALF_UP, Decimal

from app.schemas.trip_request import CurrencyCode

MINOR_UNITS: dict[CurrencyCode, int] = {
    "INR": 100,
    "USD": 100,
    "EUR": 100,
    "GBP": 100,
    "JPY": 1,
}

CURRENCY_SYMBOLS: dict[CurrencyCode, str] = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
}

# Reference FX rates per 1 USD (used as deterministic baseline when live FX is disabled).
DEFAULT_FX_PER_USD: dict[CurrencyCode, Decimal] = {
    "USD": Decimal("1.00"),
    "INR": Decimal("85.00"),
    "EUR": Decimal("0.92"),
    "GBP": Decimal("0.79"),
    "JPY": Decimal("152.00"),
}


def major_to_minor(amount: Decimal | str | int, currency: CurrencyCode) -> int:
    """Convert a major-unit monetary value (never float) into integer minor units."""
    if isinstance(amount, float):
        raise TypeError("Pass Decimal, str, or int to major_to_minor—never float.")
    dec = Decimal(str(amount))
    factor = Decimal(MINOR_UNITS[currency])
    return int((dec * factor).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def minor_to_major(amount_minor: int, currency: CurrencyCode) -> Decimal:
    """Convert integer minor units into exact major-unit Decimal."""
    factor = Decimal(MINOR_UNITS[currency])
    return Decimal(amount_minor) / factor


def format_money(amount_minor: int, currency: CurrencyCode) -> str:
    """Format integer minor units for human-readable summaries and logs."""
    symbol = CURRENCY_SYMBOLS[currency]
    major = minor_to_major(amount_minor, currency)
    if MINOR_UNITS[currency] == 1:
        return f"{symbol}{int(major):,}"
    return f"{symbol}{major:,.2f}"


def convert_minor(
    amount_minor: int,
    from_currency: CurrencyCode,
    to_currency: CurrencyCode,
    fx_per_usd: dict[CurrencyCode, Decimal] | None = None,
) -> int:
    """Convert integer minor units across currencies using exact Decimal FX arithmetic."""
    if from_currency == to_currency:
        return amount_minor
    rates = fx_per_usd or DEFAULT_FX_PER_USD
    from_major = minor_to_major(amount_minor, from_currency)
    usd_major = from_major / rates[from_currency]
    target_major = usd_major * rates[to_currency]
    return major_to_minor(target_major, to_currency)
