import { describe, expect, it } from "vitest";
import { formatMinorUnits } from "@/lib/money";

describe("formatMinorUnits", () => {
  it("formats minor units using the trip currency's fraction digits", () => {
    expect(formatMinorUnits(12345, "INR", "en-IN")).toContain("123.45");
    expect(formatMinorUnits(1234, "JPY", "en-US")).toContain("1,234");
  });

  it("rejects unsafe amounts", () => {
    expect(() => formatMinorUnits(Number.MAX_SAFE_INTEGER + 1, "USD")).toThrow(RangeError);
  });
});
