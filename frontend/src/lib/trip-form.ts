import type { CreateTripRequest } from "@/lib/api/client";

export type TripFormValues = {
  origin: string;
  destination: string;
  startDate: string;
  endDate: string;
  travelers: string;
  budget: string;
  currency: CreateTripRequest["currency"];
  pace: NonNullable<CreateTripRequest["preferences"]>["pace"];
  interests: string[];
  stayType: NonNullable<CreateTripRequest["preferences"]>["stay_type"];
  priorityCategory: "flights" | "stay" | "activities" | "";
  dietaryNotes: string;
  mobilityNotes: string;
};

export type TripFormField = keyof TripFormValues;
export type TripFormErrors = Partial<Record<TripFormField, string>>;

const currencyExponent: Record<CreateTripRequest["currency"], number> = {
  INR: 2,
  USD: 2,
  EUR: 2,
  GBP: 2,
  JPY: 0,
};

const cityCharacters = /^[\p{L}\p{M}\p{Nd} .,\u0027’\-()]+$/u;

export function normalizeCity(value: string): string {
  return value.replace(/[\s\u0085\u001c-\u001f]+/gu, " ").trim();
}

function cityError(value: string, label: string): string | undefined {
  const normalized = normalizeCity(value);
  const length = Array.from(normalized).length;
  if (length < 2 || length > 80) return `Enter a ${label} between 2 and 80 characters.`;
  if (!cityCharacters.test(normalized))
    return "Use only letters, digits, spaces, and . , ' ’ - ( ) in city names.";
  return undefined;
}

/** Parse a human-entered major-unit decimal using BigInt only. */
export function parseMajorAmount(value: string, currency: CreateTripRequest["currency"]): number {
  const exponent = currencyExponent[currency];
  const cleaned = value.trim();
  const expression =
    exponent === 0
      ? /^(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.0+)?$/
      : /^(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{0,2})?$/;
  if (!expression.test(cleaned))
    throw new RangeError("Enter a valid amount without excess decimal places.");
  const normalized = cleaned.replaceAll(",", "");
  const [whole, fractional = ""] = normalized.split(".");
  const scale = BigInt(10) ** BigInt(exponent);
  const minor =
    BigInt(whole) * scale + BigInt((fractional + "0".repeat(exponent)).slice(0, exponent) || "0");
  if (minor <= BigInt(0) || minor > BigInt(Number.MAX_SAFE_INTEGER)) {
    throw new RangeError("Budget must be positive and within the supported amount range.");
  }
  return Number(minor);
}

export function validateTripForm(values: TripFormValues, today: string): TripFormErrors {
  const errors: TripFormErrors = {};
  const originError = cityError(values.origin, "origin");
  const destinationError = cityError(values.destination, "destination");
  if (originError) errors.origin = originError;
  if (destinationError) errors.destination = destinationError;
  if (
    !errors.origin &&
    !errors.destination &&
    normalizeCity(values.origin).toLocaleLowerCase() ===
      normalizeCity(values.destination).toLocaleLowerCase()
  ) {
    errors.destination = "Origin and destination must be different.";
  }
  if (!values.startDate || values.startDate < today)
    errors.startDate = "Choose today or a future date.";
  if (!values.endDate || (values.startDate && values.endDate <= values.startDate))
    errors.endDate = "End date must be after the start date.";
  const travelers = Number(values.travelers);
  if (!Number.isInteger(travelers) || travelers < 1 || travelers > 12)
    errors.travelers = "Choose between 1 and 12 travelers.";
  try {
    parseMajorAmount(values.budget, values.currency);
  } catch (error) {
    errors.budget = error instanceof Error ? error.message : "Enter a valid positive budget.";
  }
  if (values.dietaryNotes.length > 240)
    errors.dietaryNotes = "Keep dietary notes to 240 characters or fewer.";
  if (values.mobilityNotes.length > 240)
    errors.mobilityNotes = "Keep mobility notes to 240 characters or fewer.";
  return errors;
}

export function toTripRequest(values: TripFormValues): CreateTripRequest {
  return {
    origin: normalizeCity(values.origin),
    destination: normalizeCity(values.destination),
    start_date: values.startDate,
    end_date: values.endDate,
    travelers: Number(values.travelers),
    budget_minor: parseMajorAmount(values.budget, values.currency),
    currency: values.currency,
    preferences: {
      pace: values.pace,
      interests: values.interests,
      stay_type: values.stayType,
      priority_category: values.priorityCategory || null,
      dietary_notes: values.dietaryNotes.trim(),
      mobility_notes: values.mobilityNotes.trim(),
    },
  };
}
