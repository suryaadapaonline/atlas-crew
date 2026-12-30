import { randomUUID } from "node:crypto";
import { once } from "node:events";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

class SmokeFailure extends Error {}

function check(condition, message) {
  if (!condition) throw new SmokeFailure(message);
}

function status(response, expected, label) {
  check(response.status === expected, `${label} returned HTTP ${response.status}, expected ${expected}.`);
}

function exactOrigin(input) {
  const url = URL.canParse(input) ? new URL(input) : null;
  const local = url && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  check(
    url && (url.protocol === "https:" || (local && url.protocol === "http:")) &&
      (input === url.origin || input === url.origin + "/"),
    "Supply HTTPS base URLs, or HTTP origins on localhost for local verification.",
  );
  return url.origin;
}

function securityHeaders(headers, label) {
  const csp = headers.get("content-security-policy") ?? "";
  check(/(?:^|;)\s*frame-ancestors 'none'\s*(?:;|$)/.test(csp), `${label} CSP is missing frame protection.`);
  check(!csp.includes("'unsafe-eval'"), `${label} CSP permits unsafe-eval.`);
  check(headers.get("x-frame-options")?.toUpperCase() === "DENY", `${label} is missing X-Frame-Options DENY.`);
  check(headers.get("x-content-type-options") === "nosniff", `${label} is missing nosniff.`);
  check(
    ["no-referrer", "strict-origin", "strict-origin-when-cross-origin"].includes(headers.get("referrer-policy")),
    `${label} is missing the expected Referrer-Policy.`,
  );
}

export async function checkPublicEndpoints(api, web, request = fetch) {
  const health = await request(api + "/health");
  status(health, 200, "Backend health");
  securityHeaders(health.headers, "Backend");
  const mode = await health.json();
  check(
    mode?.status === "ok" && mode.env === "production" &&
      mode.llm_mode === "fake" && mode.provider_mode === "mock",
    "Backend health must report production, fake LLM and mock providers.",
  );

  const landing = await request(web + "/");
  status(landing, 200, "Frontend landing");
  securityHeaders(landing.headers, "Frontend");
  await landing.body?.cancel();

  const preflight = (origin) => request(api + "/api/trips", {
    method: "OPTIONS",
    headers: {
      Origin: origin,
      "Access-Control-Request-Method": "POST",
      "Access-Control-Request-Headers": "authorization, content-type, idempotency-key, x-llm-mode",
    },
  });
  const allowed = await preflight(web);
  status(allowed, 200, "Allowed CORS preflight");
  check(allowed.headers.get("access-control-allow-origin") === web, "CORS did not allow the frontend origin.");
  const deniedOrigin = web === "https://atlas-smoke.invalid" ? "https://other-smoke.invalid" : "https://atlas-smoke.invalid";
  const denied = await preflight(deniedOrigin);
  check(!denied.headers.has("access-control-allow-origin"), "CORS allowed an unexpected origin.");

  const unauthorized = await request(api + "/api/trips", { headers: { Origin: web } });
  status(unauthorized, 401, "Unauthenticated trip list");
  check(unauthorized.headers.get("access-control-allow-origin") === web, "The API 401 lacks CORS headers.");
}

function tripRequest() {
  const today = Date.now();
  const dateAfter = (days) => new Date(today + days * 86400000).toISOString().slice(0, 10);
  return {
    origin: "Bengaluru",
    destination: "Goa",
    start_date: dateAfter(30),
    end_date: dateAfter(34),
    travelers: 1,
    budget_minor: 9000000,
    currency: "INR",
    preferences: { pace: "relaxed", interests: ["beaches", "food"] },
  };
}

async function waitForDone(response) {
  status(response, 200, "Trip stream");
  check(response.headers.get("content-type")?.startsWith("text/event-stream"), "Trip stream did not return SSE.");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      pending = (pending + value).replaceAll("\r\n", "\n");
      let boundary;
      while ((boundary = pending.indexOf("\n\n")) >= 0) {
        const frame = pending.slice(0, boundary);
        pending = pending.slice(boundary + 2);
        for (const line of frame.split("\n")) {
          check(line !== "event: error", "Trip stream ended in an error.");
          if (line === "event: done") return;
        }
      }
    }
    throw new SmokeFailure("Trip stream closed before done.");
  } finally {
    await reader.cancel().catch(() => {});
  }
}

// Accept only an isolated guest with an empty trip list so cleanup can recover
// trip IDs even when a successful POST response gets lost in transit.
export async function checkGuestTrip(api, web, authorization, request = fetch) {
  const send = (path, options = {}) => request(api + path, {
    ...options,
    headers: { Authorization: authorization, Origin: web, ...options.headers },
  });
  const list = async () => {
    const response = await send("/api/trips");
    status(response, 200, "Guest trip list");
    const { items } = await response.json();
    check(Array.isArray(items), "Guest trip list response is malformed.");
    return items;
  };
  check((await list()).length === 0, "The guest already has trips. Use a new isolated session.");

  const knownIds = new Set();
  const create = async () => {
    const response = await send("/api/trips", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": randomUUID(),
        "X-LLM-Mode": "fake",
      },
      body: JSON.stringify(tripRequest()),
    });
    const body = await response.json();
    if (response.status === 202) {
      check(typeof body?.trip_id === "string" && /^[a-f0-9]{32}$/.test(body.trip_id), "The trip ID is invalid.");
      knownIds.add(body.trip_id);
    }
    return { response, body };
  };

  try {
    const first = await create();
    status(first.response, 202, "Fake-LLM trip creation");
    const tripId = first.body.trip_id;

    // Make a single extra request inside the same window. When configured
    // correctly this is rejected before it can create a second trip.
    const limited = await create();
    status(limited.response, 429, "Trip rate-limit probe");
    check(limited.body?.error?.code === "rate_limited", "The 429 did not come from the trip submission rate limiter.");
    check(/^[1-9]\d*$/.test(limited.response.headers.get("retry-after") ?? ""), "The 429 lacks a valid Retry-After.");
    check(limited.response.headers.get("access-control-allow-origin") === web, "The API 429 lacks CORS headers.");
    check(
      limited.response.headers.get("access-control-expose-headers")?.toLowerCase().split(",").some(
        (header) => header.trim() === "retry-after",
      ),
      "CORS does not expose Retry-After to the browser.",
    );

    await waitForDone(await send(`/api/trips/${tripId}/stream`));
    const final = await send(`/api/trips/${tripId}`);
    status(final, 200, "Final trip");
    const result = await final.json();
    check(
      result?.status === "completed" && result?.final_plan?.selected_flight?.source === "mock",
      "Trip did not finish with a completed mock plan.",
    );
    check((await list()).some((item) => item.trip_id === tripId && item.status === "completed"),
      "The completed trip is missing from the saved list.");
  } finally {
    let cleanupFailed = false;
    try {
      for (const item of await list()) {
        if (typeof item?.trip_id === "string" && /^[a-f0-9]{32}$/.test(item.trip_id)) {
          knownIds.add(item.trip_id);
        }
      }
    } catch {
      cleanupFailed = true;
    }
    for (const tripId of knownIds) {
      try {
        const removed = await send(`/api/trips/${tripId}`, { method: "DELETE" });
        if (![204, 404].includes(removed.status)) cleanupFailed = true;
      } catch {
        cleanupFailed = true;
      }
    }
    try {
      check((await list()).length === 0, "Guest trips remain after cleanup.");
    } catch {
      cleanupFailed = true;
    }
    check(!cleanupFailed, "Could not verify trip cleanup. Check the new guest's trips before closing the browser.");
  }
}

async function run() {
  const { values } = parseArgs({
    options: { api: { type: "string" }, web: { type: "string" }, help: { type: "boolean" } },
  });
  if (values.help) {
    console.log("Usage: node scripts/prod_smoke.mjs --api <backend-origin> --web <frontend-origin>");
    console.log("Set API_RATE_LIMIT_PER_MINUTE=1 temporarily. The smoke test creates a guest and deletes its test trips.");
    return;
  }
  const api = exactOrigin(values.api);
  const web = exactOrigin(values.web);
  const request = (url, options) => fetch(url, {
    redirect: "error",
    signal: AbortSignal.timeout(90_000),
    ...options,
  });
  await checkPublicEndpoints(api, web, request);
  console.log("PASS health, CORS, anonymous API rejection and security headers");

  delete process.env.DEBUG;
  delete process.env.PWDEBUG;
  const requireFrontend = createRequire(new URL("../frontend/package.json", import.meta.url));
  const { chromium } = requireFrontend("@playwright/test");
  const browser = await chromium.launch({ headless: false, timeout: 30_000 });
  let keepOpen = false;
  try {
    const page = await browser.newPage();
    await page.goto(web + "/login?next=%2Ftrips", { timeout: 90_000 });
    console.log("Click Try the demo in Chromium. Complete CAPTCHA if prompted and click the button again.");
    const listed = await page.waitForResponse((response) => {
      const url = new URL(response.url());
      return url.origin === api && url.pathname === "/api/trips" &&
        response.request().method() === "GET" && response.status() === 200;
    }, { timeout: 180_000 });
    await page.getByText("Guest session", { exact: true }).waitFor({ timeout: 10_000 });
    const authorization = await listed.request().headerValue("authorization");
    check(authorization?.startsWith("Bearer "), "The guest trip list request did not use bearer authentication.");
    console.log("PASS demo sign-in");
    try {
      await checkGuestTrip(api, web, authorization, request);
    } catch (error) {
      if (error instanceof SmokeFailure && error.message.startsWith("Could not verify trip cleanup")) {
        // Keep the session available for manual cleanup from the dashboard.
        keepOpen = true;
        await page.reload({ timeout: 30_000 }).catch(() => {});
        console.error(error.message);
        console.error("Close the Chromium window when finished.");
        if (browser.isConnected()) await once(browser, "disconnected");
      }
      throw error;
    }
    console.log("PASS fake-LLM trip, SSE, persisted plan, rate-limit response and trip cleanup");
    console.log("The anonymous Auth account remains. You can remove it in Supabase.");
  } finally {
    if (!keepOpen) await browser.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  run().catch((error) => {
    // Playwright and fetch errors can include raw request metadata.
    console.error(error instanceof SmokeFailure
      ? error.message
      : "Smoke test failed. Check URLs, backend reachability, Chromium installation and demo sign-in.");
    process.exitCode = 1;
  });
}
