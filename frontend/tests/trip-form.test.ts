import { describe, expect, it } from "vitest";
import {
  normalizeCity,
  parseMajorAmount,
  toTripRequest,
  validateTripForm,
  type TripFormValues,
} from "@/lib/trip-form";

describe("parseMajorAmount", () => {
  it("parses grouped major-unit decimals using integer arithmetic", () => {
    expect(parseMajorAmount("29,000.50", "INR")).toBe(2_900_050);
  });

  it("respects zero-decimal JPY", () => {
    expect(parseMajorAmount("1,234", "JPY")).toBe(1_234);
    expect(() => parseMajorAmount("1,234.50", "JPY")).toThrow(RangeError);
  });

  it("rejects malformed grouping, excess precision, and zero", () => {
    expect(() => parseMajorAmount("29,00.50", "INR")).toThrow(RangeError);
    expect(() => parseMajorAmount("10.001", "USD")).toThrow(RangeError);
    expect(() => parseMajorAmount("0", "EUR")).toThrow(RangeError);
  });
});

const validValues: TripFormValues = {
  origin: "Bengaluru",
  destination: "Goa",
  startDate: "2027-01-10",
  endDate: "2027-01-14",
  travelers: "2",
  budget: "29,000.50",
  currency: "INR",
  pace: "relaxed",
  interests: ["beaches", "food"],
  stayType: "hotel",
  priorityCategory: "activities",
  dietaryNotes: "Vegetarian",
  mobilityNotes: "",
};

describe("validateTripForm", () => {
  it("accepts a valid route, future dates, budget, and traveler count", () => {
    expect(validateTripForm(validValues, "2027-01-01")).toEqual({});
  });

  it("reports distinct-route, date-order, past-date, traveler-bound, and budget errors", () => {
    const errors = validateTripForm(
      {
        ...validValues,
        destination: " bengaluru ",
        startDate: "2026-12-31",
        endDate: "2026-12-30",
        travelers: "13",
        budget: "bad",
      },
      "2027-01-01",
    );
    expect(errors.destination).toMatch(/different/);
    expect(errors.startDate).toMatch(/today or a future/);
    expect(errors.endDate).toMatch(/after the start/);
    expect(errors.travelers).toMatch(/1 and 12/);
    expect(errors.budget).toBeDefined();
  });

  it("normalizes city whitespace and rejects stray punctuation inline", () => {
    expect(normalizeCity("  New   Delhi ")).toBe("New Delhi");
    expect(
      validateTripForm({ ...validValues, destination: "Goa`" }, "2027-01-01").destination,
    ).toMatch(/Use only letters/);
    expect(
      validateTripForm({ ...validValues, destination: "श्रीनगर" }, "2027-01-01").destination,
    ).toBeUndefined();
    expect(
      toTripRequest({ ...validValues, origin: "  New   Delhi  ", destination: " goa " }),
    ).toMatchObject({ origin: "New Delhi", destination: "goa" });
  });
});
