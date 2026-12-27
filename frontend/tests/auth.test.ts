import { afterEach, describe, expect, it, vi } from "vitest";
import { mapAuthError, signupNeedsConfirmation } from "@/lib/auth/errors";
import { safeNextPath, loginPathForCurrentPage } from "@/lib/auth/redirect";
import { validateAuthInput } from "@/lib/auth/validation";
import { getSupabaseConfigurationMessage, readSupabasePublicConfig } from "@/lib/supabase/config";

afterEach(() => vi.unstubAllEnvs());

describe("auth redirects", () => {
  it.each(["//evil.com", "https://evil.com", "\\\\evil.com", "javascript:alert(1)"])(
    "rejects an external next path: %s",
    (value) => expect(safeNextPath(value)).toBe("/trips"),
  );

  it("keeps relative in-app paths with query and fragment", () => {
    expect(safeNextPath("/trips/abc?tab=plan#day-2")).toBe("/trips/abc?tab=plan#day-2");
    expect(loginPathForCurrentPage("/trips/abc", "?view=plan", "session-expired")).toContain(
      "next=%2Ftrips%2Fabc%3Fview%3Dplan",
    );
  });
});

describe("auth form validation and errors", () => {
  it("validates email and the signup password length", () => {
    expect(validateAuthInput("signup", "bad", "short")).toEqual({
      email: "Enter a valid email address.",
      password: "Use at least 8 characters.",
    });
    expect(validateAuthInput("login", "a@b.test", "short")).toEqual({});
  });

  it.each([
    [{ code: "invalid_credentials", status: 400 }, "invalid-credentials"],
    [{ code: "user_already_exists", status: 400 }, "email-exists"],
    [{ code: "weak_password", status: 422 }, "weak-password"],
    [{ code: "over_email_send_rate_limit", status: 429 }, "rate-limited"],
    [{ code: "email_address_invalid", status: 400 }, "unknown"],
    [{ code: "email_not_confirmed", status: 400 }, "invalid-credentials"],
    [{ code: "invalid_api_key", status: 401 }, "configuration"],
    [{ name: "SupabaseConfigurationError" }, "configuration"],
    [{ name: "TypeError" }, "network"],
  ] as const)("maps Supabase auth errors", (error, expected) => {
    expect(mapAuthError(error).kind).toBe(expected);
  });

  it("distinguishes signup confirmation from an immediate session", () => {
    expect(signupNeedsConfirmation(null)).toBe(true);
    expect(signupNeedsConfirmation({ access_token: "present" })).toBe(false);
  });

  it("reports exactly which required public Supabase setting is missing", () => {
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://project.supabase.co");
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_ANON_KEY", "   ");
    expect(getSupabaseConfigurationMessage()).toContain(
      "NEXT_PUBLIC_SUPABASE_ANON_KEY is missing or empty",
    );
    expect(() => readSupabasePublicConfig()).toThrow(/NEXT_PUBLIC_SUPABASE_ANON_KEY/);
  });
});
