export type CurrencyCode = "INR" | "USD" | "EUR" | "GBP" | "JPY";

/** Formats a backend minor-unit amount without changing or aggregating its value. */
export function formatMinorUnits(
  amountMinor: number,
  currency: CurrencyCode,
  locale = "en-IN",
): string {
  if (!Number.isSafeInteger(amountMinor)) {
    throw new RangeError("Minor-unit amounts must be safe integers.");
  }
  const fractionDigits =
    new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
    }).resolvedOptions().maximumFractionDigits ?? 2;
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
  }).format(amountMinor / 10 ** fractionDigits);
}
