"""Deterministic numeric guard for Manager Finalize narrative text."""

import re
from decimal import Decimal, InvalidOperation

from app.schemas.plan import BudgetReport
from app.schemas.trip_request import CurrencyCode
from app.services.money import major_to_minor

CURRENCY_TOKEN_RE = re.compile(
    r"(?:(?P<sym>[₹$€£¥]|Rs\.?|INR|USD|EUR|GBP|JPY)\s*(?P<num1>\d[\d,]*(?:\.\d{1,2})?))"
    r"|(?:(?P<num2>\d[\d,]*(?:\.\d{1,2})?)\s*(?P<code>INR|USD|EUR|GBP|JPY))",
    flags=re.IGNORECASE,
)

SYMBOL_TO_CURRENCY: dict[str, CurrencyCode] = {
    "₹": "INR",
    "RS": "INR",
    "RS.": "INR",
    "INR": "INR",
    "$": "USD",
    "USD": "USD",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
    "¥": "JPY",
    "JPY": "JPY",
}


def allowed_minor_amounts(report: BudgetReport | None, budget_minor: int) -> set[int]:
    """Return all verified monetary minor-unit figures present in the BudgetReport."""
    allowed: set[int] = {budget_minor}
    if report is not None:
        allowed.update(
            {
                report.flights_minor,
                report.stay_minor,
                report.activities_minor,
                report.daily_living_minor,
                report.total_minor,
                report.budget_minor,
                report.remaining_minor,
                report.overrun_minor,
            }
        )
    return allowed


def guard_narrative_summary(
    narrative: str,
    *,
    currency: CurrencyCode,
    budget_minor: int,
    budget_report: BudgetReport | None,
    fallback_summary: str,
) -> tuple[str, bool]:
    """
    Verify every currency amount mentioned in narrative matches BudgetReport.

    Returns (text_to_use, passed_guard). If any currency amount is hallucinated,
    mismatched, or unparseable, discards narrative and returns fallback_summary.
    """
    cleaned = narrative.strip()
    if not cleaned:
        return fallback_summary, False

    allowed = allowed_minor_amounts(budget_report, budget_minor)
    for match in CURRENCY_TOKEN_RE.finditer(cleaned):
        raw_sym = (match.group("sym") or match.group("code") or "").strip().upper()
        raw_num = (match.group("num1") or match.group("num2") or "").replace(",", "")
        token_currency = SYMBOL_TO_CURRENCY.get(raw_sym)
        if token_currency is None or token_currency != currency:
            return fallback_summary, False
        try:
            parsed_minor = major_to_minor(Decimal(raw_num), currency)
        except (InvalidOperation, ValueError):
            return fallback_summary, False
        if parsed_minor not in allowed:
            return fallback_summary, False

    return cleaned, True
