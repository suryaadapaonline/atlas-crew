import { describe, expect, it } from "vitest";
import { ApiClientError } from "@/lib/api/client";
import { SSEParser, streamTrip } from "@/lib/api/sse";
import type { SessionAuthClient } from "@/lib/api/client";

const authClient: SessionAuthClient = {
  auth: {
    getSession: async () => ({ data: { session: { access_token: "test-token" } } }),
    refreshSession: async () => ({ data: { session: { access_token: "refreshed-token" } } }),
    signOut: async () => undefined,
  },
};

describe("SSEParser", () => {
  it("parses chunked frames, event IDs, multiline data, and comments", () => {
    const parser = new SSEParser();
    expect(
      parser.push(': heartbeat\r\nid: 8\r\nevent: agent_progress\r\ndata: {"message":\r\n'),
    ).toEqual([]);
    expect(parser.push('data: "working"}\r\n\r\n')).toEqual([
      { id: "8", event: "agent_progress", data: '{"message":\n"working"}' },
    ]);
  });

  it("flushes a final unterminated frame", () => {
    const parser = new SSEParser();
    expect(parser.push("id: 2\nevent: done\ndata: {}", true)).toEqual([
      { id: "2", event: "done", data: "{}" },
    ]);
  });
});

function serializedEvent(eventType: "done" | "error", agent: "system" | "flight" = "system") {
  return JSON.stringify({
    trip_id: "trip-1",
    seq: 1,
    run_seq: 1,
    agent,
    event_type: eventType,
    revision_no: 0,
    message: eventType,
    payload: { status: "completed" },
  });
}

describe("streamTrip stop and retry behavior", () => {
  it.each(["done", "error"] as const)("does not reconnect after terminal %s", async (eventType) => {
    let calls = 0;
    const fetcher: typeof fetch = async () => {
      calls += 1;
      return new Response(`id: 1\ndata: ${serializedEvent(eventType)}\n\n`);
    };
    const controller = new AbortController();

    await streamTrip("trip-1", () => undefined, {
      signal: controller.signal,
      fetcher,
      authClient,
      apiBaseUrl: "http://test",
    });

    expect(calls).toBe(1);
  });

  it.each([404, 429] as const)("does not retry HTTP %s", async (status) => {
    let calls = 0;
    const fetcher: typeof fetch = async () => {
      calls += 1;
      return new Response(
        JSON.stringify({ error: { code: "request_error", message: "Rejected." } }),
        {
          status,
          headers: { "Content-Type": "application/json" },
        },
      );
    };

    await expect(
      streamTrip("trip-1", () => undefined, {
        signal: new AbortController().signal,
        fetcher,
        authClient,
        apiBaseUrl: "http://test",
        retryDelay: () => 0,
      }),
    ).rejects.toBeInstanceOf(ApiClientError);
    expect(calls).toBe(1);
  });

  it("caps retries after transient server errors", async () => {
    let calls = 0;
    const fetcher: typeof fetch = async () => {
      calls += 1;
      return new Response(JSON.stringify({ error: { code: "upstream", message: "Try again." } }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      });
    };

    await expect(
      streamTrip("trip-1", () => undefined, {
        signal: new AbortController().signal,
        fetcher,
        authClient,
        apiBaseUrl: "http://test",
        maxRetries: 2,
        retryDelay: () => 0,
      }),
    ).rejects.toMatchObject({ status: 503 });
    expect(calls).toBe(3);
  });
});
