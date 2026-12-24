import { describe, expect, it } from "vitest";
import { formatLocalDateTime, formatLocalTime } from "@/lib/time";

describe("local time formatting", () => {
  it("keeps naive flight clock fields unchanged and shows the supplied zone", () => {
    expect(formatLocalDateTime("2027-01-10T08:30:00", "Asia/Kolkata")).toBe(
      "2027-01-10 08:30 (Asia/Kolkata)",
    );
    expect(formatLocalDateTime("2027-01-10T08:30:00", "America/Los_Angeles")).toBe(
      "2027-01-10 08:30 (America/Los_Angeles)",
    );
  });

  it("keeps activity times local to the day-plan zone", () => {
    expect(formatLocalTime("17:45:00", "Europe/Paris")).toBe("17:45 (Europe/Paris)");
  });

  it("rejects offset-bearing values that could shift the displayed wall time", () => {
    expect(() => formatLocalDateTime("2027-01-10T08:30:00Z", "Asia/Kolkata")).toThrow(RangeError);
    expect(() => formatLocalTime("08:30+05:30", "Asia/Kolkata")).toThrow(RangeError);
  });
});
