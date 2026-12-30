import { describe, expect, it } from "vitest";
import { securityHeaders } from "../security-headers";

describe("security headers", () => {
  it("allows configured API, Auth and CAPTCHA origins in production", () => {
    const headers = securityHeaders({
      apiUrl: "https://planner.example",
      supabaseUrl: "https://atlas.supabase.co/",
      turnstileEnabled: true,
      development: false,
    });
    const csp = headers.find(({ key }) => key === "Content-Security-Policy")?.value;
    expect(csp).toContain("connect-src 'self' https://planner.example https://atlas.supabase.co;");
    expect(csp).toContain("frame-src https://challenges.cloudflare.com;");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).not.toContain("unsafe-eval");
  });

  it("excludes malformed origins and disables iframe sources without CAPTCHA", () => {
    const headers = securityHeaders({
      apiUrl: "https://host.example; script-src *",
      supabaseUrl: "ftp://atlas.example",
      turnstileEnabled: false,
      development: false,
    });
    const csp = headers.find(({ key }) => key === "Content-Security-Policy")?.value;
    expect(csp).toContain("connect-src 'self';");
    expect(csp).toContain("frame-src 'none'");
  });
});
