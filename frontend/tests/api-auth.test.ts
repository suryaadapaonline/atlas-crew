import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiClientError,
  describeApiFailure,
  fetchWithSession,
  getApiBaseUrl,
  type SessionAuthClient,
} from "@/lib/api/client";
import { streamTrip } from "@/lib/api/sse";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function fakeAuthClient(): SessionAuthClient & {
  auth: SessionAuthClient["auth"] & {
    refreshSession: ReturnType<typeof vi.fn>;
    signOut: ReturnType<typeof vi.fn>;
  };
} {
  return {
    auth: {
      getSession: vi.fn().mockResolvedValue({ data: { session: { access_token: "first-token" } } }),
      refreshSession: vi
        .fn()
        .mockResolvedValue({ data: { session: { access_token: "fresh-token" } } }),
      signOut: vi.fn().mockResolvedValue({ error: null }),
    },
  };
}

function unauthorized(): Response {
  return new Response(
    JSON.stringify({ error: { code: "unauthorized", message: "Unauthorized." } }),
    {
      status: 401,
      headers: { "Content-Type": "application/json" },
    },
  );
}

describe("authenticated API fetch", () => {
  it("validates the configured API base URL and explains fetch/CORS failures", () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000/");
    expect(getApiBaseUrl()).toBe("http://127.0.0.1:8000");
    expect(describeApiFailure(new TypeError("Failed to fetch"))).toContain(
      "API_CORS_ORIGINS includes http://localhost:3000",
    );
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "   ");
    expect(() => getApiBaseUrl()).toThrow(/NEXT_PUBLIC_API_BASE_URL is empty/);
  });

  it("attaches the current bearer token", async () => {
    const authClient = fakeAuthClient();
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    await fetchWithSession("https://api.test/trips", {}, { authClient, fetcher });
    const init = fetcher.mock.calls[0][1] as RequestInit;
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer first-token");
  });

  it("refreshes once, retries once, and signs out when the retry is still 401", async () => {
    const authClient = fakeAuthClient();
    const fetcher = vi.fn().mockResolvedValue(unauthorized());
    const onAuthFailure = vi.fn();
    const response = await fetchWithSession(
      "https://api.test/trips",
      {},
      { authClient, fetcher, onAuthFailure },
    );
    expect(response.status).toBe(401);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(authClient.auth.refreshSession).toHaveBeenCalledTimes(1);
    expect(authClient.auth.signOut).toHaveBeenCalledTimes(1);
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
    const retryInit = fetcher.mock.calls[1][1] as RequestInit;
    expect(new Headers(retryInit.headers).get("Authorization")).toBe("Bearer fresh-token");
  });

  it.each([
    ["development", "jwks_fetch_failed", "jwks_fetch_failed"],
    ["development", "untrusted response", null],
    ["production", "jwks_fetch_failed", null],
  ] as const)(
    "redirects with only an allowed final reason in %s",
    async (env, reason, expected) => {
      vi.stubEnv("NODE_ENV", env);
      const assign = vi.fn();
      vi.stubGlobal("window", { location: { assign, pathname: "/trips", search: "?page=2" } });
      const rejection = (value: string) =>
        Response.json(
          {
            error: {
              code: "unauthorized",
              message: "private context",
              details: [{ reason: value }],
            },
          },
          { status: 401 },
        );
      const fetcher = vi
        .fn()
        .mockResolvedValueOnce(rejection("expired"))
        .mockResolvedValueOnce(rejection(reason));
      const authClient = fakeAuthClient();
      const result = await fetchWithSession("https://api.test/trips", {}, { authClient, fetcher });
      expect(result.bodyUsed).toBe(false);
      expect(authClient.auth.refreshSession).toHaveBeenCalledOnce();
      expect(assign).toHaveBeenCalledOnce();
      const url = new URL(assign.mock.calls[0][0] as string, "https://app.test");
      expect(url.pathname).toBe("/login");
      expect(url.searchParams.get("next")).toBe("/trips?page=2");
      expect(url.searchParams.get("message")).toBe("session-expired");
      expect(url.searchParams.get("reason")).toBe(expected);
      expect(url.href).not.toContain("private");
    },
  );

  it("does not refresh or retry a 403", async () => {
    const authClient = fakeAuthClient();
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 403 }));
    const response = await fetchWithSession("https://api.test/trips", {}, { authClient, fetcher });
    expect(response.status).toBe(403);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(authClient.auth.refreshSession).not.toHaveBeenCalled();
  });
});

describe("SSE session recovery", () => {
  it("refreshes once on 401 and opens the stream with the refreshed token", async () => {
    const authClient = fakeAuthClient();
    const sse = [
      "id: 1",
      "event: done",
      `data: ${JSON.stringify({
        trip_id: "trip-1",
        seq: 1,
        run_seq: 1,
        agent: "system",
        event_type: "done",
        revision_no: 0,
        message: "Finished.",
        payload: {},
        timestamp: "2026-12-26T00:00:00Z",
      })}`,
      "",
      "",
    ].join("\n");
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(unauthorized())
      .mockResolvedValueOnce(
        new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
      );
    const onEvent = vi.fn();
    await streamTrip("trip-1", onEvent, {
      signal: new AbortController().signal,
      apiBaseUrl: "https://api.test",
      authClient,
      fetcher,
    });
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(authClient.auth.refreshSession).toHaveBeenCalledTimes(1);
    expect(authClient.auth.signOut).not.toHaveBeenCalled();
    expect(new Headers(fetcher.mock.calls[1][1].headers).get("Authorization")).toBe(
      "Bearer fresh-token",
    );
    expect(onEvent).toHaveBeenCalledTimes(1);
  });

  it("does not loop after the refreshed SSE request also returns 401", async () => {
    const authClient = fakeAuthClient();
    const fetcher = vi.fn().mockResolvedValue(unauthorized());
    await expect(
      streamTrip("trip-1", () => undefined, {
        signal: new AbortController().signal,
        apiBaseUrl: "https://api.test",
        authClient,
        fetcher,
      }),
    ).rejects.toBeInstanceOf(ApiClientError);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(authClient.auth.refreshSession).toHaveBeenCalledTimes(1);
    expect(authClient.auth.signOut).toHaveBeenCalledTimes(1);
  });
});
