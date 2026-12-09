"""Unit tests for deterministic minor-unit money helpers."""

from decimal import Decimal

import pytest

from app.services.money import convert_minor, format_money, major_to_minor, minor_to_major


def test_major_to_minor_rejects_floats() -> None:
    with pytest.raises(TypeError):
        major_to_minor(12.34, "USD")  # type: ignore[arg-type]


def test_major_and_minor_conversions_respect_currency_scale() -> None:
    assert major_to_minor(Decimal("125.50"), "INR") == 12550
    assert minor_to_major(12550, "INR") == Decimal("125.50")
    assert major_to_minor("1500", "JPY") == 1500
    assert minor_to_major(1500, "JPY") == Decimal(1500)


def test_format_money() -> None:
    assert format_money(4500000, "INR") == "₹45,000.00"
    assert format_money(12345, "USD") == "$123.45"
    assert format_money(15000, "JPY") == "¥15,000"


def test_convert_minor_across_currencies() -> None:
    # 100 USD -> 8500 INR (850000 paise) under default FX table.
    assert convert_minor(10000, "USD", "INR") == 850000
    assert convert_minor(850000, "INR", "USD") == 10000
    assert convert_minor(5000, "USD", "USD") == 5000
