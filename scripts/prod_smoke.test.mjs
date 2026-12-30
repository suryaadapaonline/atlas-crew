import assert from "node:assert/strict";
import test from "node:test";
import { checkGuestTrip, checkPublicEndpoints } from "./prod_smoke.mjs";

const api = "https://api.example.invalid";
const web = "https://web.example.invalid";
const headers = {
  "content-security-policy": "default-src 'self'; frame-ancestors 'none'",
  "x-frame-options": "DENY",
  "x-content-type-options": "nosniff",
  "referrer-policy": "strict-origin-when-cross-origin",
};
const health = { status: "ok", env: "production", provider_mode: "mock", llm_mode: "fake" };

function publicAPI({ badCors = false, missingCsp = false } = {}) {
  return async (url, options) => {
    if (url === api + "/health") return Response.json(health, { headers });
    if (url === web + "/") return new Response("", { headers: missingCsp ? {} : headers });
    assert.equal(url, api + "/api/trips");
    const origin = options.headers.Origin;
    const cors = origin === web || badCors ? { "access-control-allow-origin": origin } : {};
    if (options.method === "OPTIONS") return new Response(null, { headers: cors });
    return new Response(null, { status: 401, headers: cors });
  };
}

test("public smoke checks health, security headers, CORS and 401", async () => {
  await checkPublicEndpoints(api, web, publicAPI());
});

test("public smoke rejects a missing CSP or unexpected CORS origin", async () => {
  await assert.rejects(checkPublicEndpoints(api, web, publicAPI({ missingCsp: true })), /CSP/);
  await assert.rejects(checkPublicEndpoints(api, web, publicAPI({ badCors: true })), /unexpected origin/);
});

function guestAPI({ allowExtra = false, failStream = false } = {}) {
  const ids = new Set();
  const submittedKeys = new Set();
  const request = async (url, options) => {
    assert.equal(options.headers.Authorization.startsWith("Bearer "), true);
    assert.equal(options.headers.Origin, web);
    const path = new URL(url).pathname;
    if (path === "/api/trips") {
      if (options.method !== "POST") {
        return Response.json({ items: [...ids].map((trip_id) => ({ trip_id, status: "completed" })) });
      }
      assert.equal(options.headers["X-LLM-Mode"], "fake");
      assert.equal(Number.isInteger(JSON.parse(options.body).budget_minor), true);
      submittedKeys.add(options.headers["Idempotency-Key"]);
      if (ids.size > 0 && !allowExtra) {
        return Response.json({ error: { code: "rate_limited" } }, {
          status: 429,
          headers: {
            "access-control-allow-origin": web,
            "access-control-expose-headers": "Retry-After",
            "retry-after": "60",
          },
        });
      }
      const tripId = String(ids.size + 1).padStart(32, "0");
      ids.add(tripId);
      return Response.json({ trip_id: tripId }, { status: 202 });
    }
    const tripId = path.split("/")[3];
    assert(ids.has(tripId));
    if (options.method === "DELETE") {
      ids.delete(tripId);
      return new Response(null, { status: 204 });
    }
    if (path.endsWith("/stream")) {
      const stream = new ReadableStream({
        start(controller) {
          const encode = (text) => new TextEncoder().encode(text);
          controller.enqueue(encode(": heartbeat\r"));
          controller.enqueue(encode("\n\r\nid: 1\n"));
          controller.enqueue(encode(failStream ? "event: error\n\n" : "event: done\n\n"));
          controller.close();
        },
      });
      return new Response(stream, { headers: { "content-type": "text/event-stream" } });
    }
    return Response.json({
      status: "completed",
      final_plan: { selected_flight: { source: "mock" } },
    });
  };
  return { request, ids, submittedKeys };
}

test("guest smoke validates done, the completed mock plan, and 429, then cleans up", async () => {
  const { request, ids, submittedKeys } = guestAPI();
  await checkGuestTrip(api, web, "Bearer fixture", request);
  assert.equal(submittedKeys.size, 2);
  assert.equal(ids.size, 0);
});

test("guest smoke deletes an unexpectedly accepted rate-limit probe", async () => {
  const { request, ids } = guestAPI({ allowExtra: true });
  await assert.rejects(checkGuestTrip(api, web, "Bearer fixture", request), /expected 429/);
  assert.equal(ids.size, 0);
});

test("guest smoke deletes the trip after a stream error", async () => {
  const { request, ids } = guestAPI({ failStream: true });
  await assert.rejects(checkGuestTrip(api, web, "Bearer fixture", request), /stream ended in an error/);
  assert.equal(ids.size, 0);
});
