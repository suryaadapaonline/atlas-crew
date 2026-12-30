import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { networkInterfaces } from "node:os";
import { createServer, type Server } from "node:http";
import { createPrivateKey, generateKeyPairSync, sign } from "node:crypto";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

const viewports = [360, 768, 1280] as const;
const modes = ["light", "dark"] as const;
const screenshotDirectory = path.resolve(process.cwd(), "..", "docs", "screenshots");
const authOrigin = "http://127.0.0.1:54321";
test.skip(
  process.env.E2E_REAL_AUTH === "1",
  "Use the signed local Auth fixture for visual coverage.",
);
const authUser = {
  id: "c1111111-1111-4111-8111-111111111111",
  aud: "authenticated",
  role: "authenticated",
  email: "atlas.test@example.com",
  app_metadata: { provider: "email", providers: ["email"] },
  user_metadata: {},
  identities: [],
  created_at: "2026-12-01T00:00:00.000Z",
};
const guestUser = {
  ...authUser,
  id: "c3333333-3333-4333-8333-333333333333",
  email: "",
  is_anonymous: true,
};

let authServer: Server;
let privateKeyPem: string;
let publicJwk: Record<string, unknown>;
const signingKeyId = `atlas-visual-test-key-${process.pid}`;

test.beforeAll(async () => {
  const pair = generateKeyPairSync("rsa", { modulusLength: 2048 });
  privateKeyPem = pair.privateKey.export({ format: "pem", type: "pkcs8" }).toString();
  publicJwk = {
    ...(pair.publicKey.export({ format: "jwk" }) as Record<string, unknown>),
    kid: signingKeyId,
    alg: "RS256",
    use: "sig",
  };
  authServer = createServer(async (request, response) => {
    const url = new URL(request.url ?? "/", authOrigin);
    response.setHeader("Access-Control-Allow-Origin", request.headers.origin ?? "*");
    response.setHeader("Access-Control-Allow-Credentials", "true");
    response.setHeader(
      "Access-Control-Allow-Headers",
      "apikey, authorization, content-type, idempotency-key, x-client-info, x-supabase-api-version",
    );
    response.setHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
    if (request.method === "OPTIONS") {
      response.writeHead(204).end();
      return;
    }
    if (
      url.pathname.startsWith("/api/trips") &&
      (request.method === "POST" || /\/api\/trips\/[a-f0-9]{32}(?:\/stream)?$/.test(url.pathname))
    ) {
      const chunks: Buffer[] = [];
      for await (const chunk of request) chunks.push(Buffer.from(chunk));
      const upstream = await fetch(`http://127.0.0.1:8001${url.pathname}${url.search}`, {
        method: request.method,
        headers: {
          Authorization: request.headers.authorization ?? "",
          "Content-Type": "application/json",
        },
        body: request.method === "POST" ? Buffer.concat(chunks).toString() : undefined,
      });
      response.writeHead(upstream.status, {
        "Content-Type": upstream.headers.get("content-type") ?? "application/json",
      });
      response.end(await upstream.text());
      return;
    }
    // Serve the guard over HTTP. Browser routing disables the cache in Chromium,
    // which makes Next.js skip the development prerender checks we want to run.
    if (request.method === "GET" && url.pathname === "/api/trips") {
      response
        .writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify({ items: [savedTrip], offset: 0, limit: 12 }));
      return;
    }
    if (request.method === "GET" && url.pathname === "/api/trips/finished") {
      response
        .writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify(finishedTrip));
      return;
    }
    if (url.pathname.endsWith("/.well-known/jwks.json")) {
      response
        .writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify({ keys: [publicJwk] }));
      return;
    }
    if (request.method === "POST" && /\/(?:signup|token)$/.test(url.pathname)) {
      const anonymous = url.pathname.endsWith("/signup");
      const accessToken = createVisualJwt(privateKeyPem, anonymous);
      response.writeHead(200, { "Content-Type": "application/json" }).end(
        JSON.stringify({
          access_token: accessToken,
          token_type: "bearer",
          expires_in: 3600,
          expires_at: Math.floor(Date.now() / 1000) + 3600,
          refresh_token: "visual-test-refresh-token",
          user: anonymous ? guestUser : authUser,
        }),
      );
      return;
    }
    if (url.pathname.endsWith("/user") && request.method === "GET") {
      response.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(authUser));
      return;
    }
    if (url.pathname.endsWith("/logout") && request.method === "POST") {
      response.writeHead(204).end();
      return;
    }
    response
      .writeHead(404, { "Content-Type": "application/json" })
      .end(JSON.stringify({ message: "not found" }));
  });
  await new Promise<void>((resolve) => authServer.listen(54321, "127.0.0.1", resolve));
});

test.afterAll(async () => {
  if (!authServer?.listening) return;
  await new Promise<void>((resolve, reject) =>
    authServer.close((error) => (error ? reject(error) : resolve())),
  );
});

test.afterEach(async () => {
  const errors = await readFile(
    `node_modules/.cache/atlas-next-${test.info().project.name}.errors.log`,
    "utf8",
  );
  expect(errors, "Next.js server errors").toBe("");
});

test("protected routes render with a session and redirect guests without sending protected UI", async ({
  browser,
  page,
}) => {
  const browserErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") browserErrors.push(message.text());
  });
  page.on("pageerror", (error) => browserErrors.push(error.message));
  await page.goto("/login?next=%2Ftrips");
  await page.getByLabel("Email").fill(authUser.email);
  await page.getByLabel("Password").fill("Visual-test-password-42");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL("/trips");
  await expect(page.getByRole("heading", { name: "Goa" })).toBeVisible();
  await page.getByRole("link", { name: "Plan a trip" }).click();
  await expect(page).toHaveURL("/trips/new");

  const routes = [
    ["/trips/new", "Where would you like to go?"],
    ["/trips/finished", "Your journey"],
    ["/trips", "Goa"],
  ] as const;
  await expect(page.getByRole("heading", { name: routes[0][1] })).toBeVisible();
  await assertNoNextErrorOverlay(page);
  for (const [pathname, heading] of routes) {
    const response = await page.goto(pathname);
    expect(response?.status()).toBe(200);
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    await assertNoNextErrorOverlay(page);
  }
  expect(browserErrors, "Browser errors on authenticated routes").toEqual([]);

  const guest = await browser.newContext();
  try {
    for (const [pathname, heading] of routes) {
      const target = `${pathname}?from=guard`;
      const response = await guest.request.get(new URL(target, page.url()).href, {
        maxRedirects: 0,
      });
      expect(response.status()).toBe(307);
      const location = new URL(response.headers().location, response.url());
      expect(location.pathname).toBe("/login");
      expect(location.searchParams.get("next")).toBe(target);
      expect(await response.text()).not.toContain(heading);
    }
  } finally {
    await guest.close();
  }
});

test("protected routes accept demo sign-in and send security headers", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(error.message));
  for (const pathname of ["/", "/login"]) {
    const response = await page.goto(pathname);
    const headers = response?.headers() ?? {};
    expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
    expect(headers["content-security-policy"]).toContain(authOrigin);
    if (test.info().project.name === "production") {
      expect(headers["content-security-policy"]).not.toContain("'unsafe-eval'");
    }
    expect(headers["x-content-type-options"]).toBe("nosniff");
    expect(headers["x-frame-options"]).toBe("DENY");
    expect(headers["referrer-policy"]).toBe("strict-origin-when-cross-origin");
    await expect(page.getByRole("button", { name: "Try the demo" })).toBeVisible();
  }
  await page.goto("/");
  await Promise.all([
    page.waitForResponse((response) => response.url() === authOrigin + "/auth/v1/signup"),
    page.getByRole("button", { name: "Try the demo" }).click(),
  ]);
  await expect(page).toHaveURL("/trips/new");
  await expect(page.getByText("Guest session")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Where would you like to go?" })).toBeVisible();
  await assertNoNextErrorOverlay(page);
  expect(errors).toEqual([]);
});

test("protected routes submit invalid and valid planner forms through the real backend", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  await page.goto("/login?next=%2Ftrips%2Fnew");
  await page.getByLabel("Email").fill(authUser.email);
  await page.getByLabel("Password").fill("Visual-test-password-42");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("button", { name: "Build my trip" })).toBeVisible();
  await page.getByRole("button", { name: "Build my trip" }).click();
  await expect(page.getByText("Please correct the following fields.")).toBeVisible();
  await expect(page.getByLabel("Starting city")).toBeFocused();
  await page.getByLabel("Starting city").fill("Bengaluru");
  await page.getByLabel("Destination", { exact: true }).fill("Goa");
  await page.getByLabel("Depart on").fill("2028-06-10");
  await page.getByLabel("Return on").fill("2028-06-14");
  await page.getByLabel("Total budget").fill("90000");
  await page.getByRole("button", { name: "Build my trip" }).click();
  await expect(page).toHaveURL(/\/trips\/[a-f0-9]{32}$/);
  await expect(page.getByRole("heading", { name: "Your journey" })).toBeVisible();
  await assertNoNextErrorOverlay(page);
  expect(errors).toEqual([]);
});

test("planner form hydrates on localhost, loopback IP, and LAN IP", async ({ page }) => {
  test.skip(test.info().project.name !== "development");
  const lan = Object.values(networkInterfaces()).flatMap((entries) =>
    (entries ?? [])
      .filter((entry) => entry.family === "IPv4" && !entry.internal)
      .map((entry) => entry.address),
  )[0];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  for (const host of ["localhost", "127.0.0.1", ...(lan ? [lan] : [])]) {
    await page.goto(`http://${host}:3010/login?next=%2Ftrips%2Fnew`);
    await page.getByLabel("Email").fill(authUser.email);
    await page.getByLabel("Password").fill("Visual-test-password-42");
    await page.getByRole("button", { name: "Log in" }).click();
    await expect(page.getByRole("button", { name: "Build my trip" })).toBeVisible();
    await page.getByRole("button", { name: "Build my trip" }).click();
    await expect(page.getByText("Please correct the following fields.")).toBeVisible();
    await assertNoNextErrorOverlay(page);
  }
  expect(errors).toEqual([]);
});

test("landing, planner, live trip and finished plan fit at all supported sizes and themes", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  await mkdir(screenshotDirectory, { recursive: true });

  for (const theme of modes) {
    for (const width of viewports) {
      const context = await browser.newContext({ viewport: { width, height: 960 } });
      await context.addInitScript((savedTheme) => {
        window.localStorage.setItem("atlas-theme", savedTheme);
      }, theme);
      const page = await context.newPage();
      let dashboardMode: "empty" | "populated" = "empty";
      const consoleErrors: string[] = [];
      page.on("console", (message) => {
        if (message.type() === "error") consoleErrors.push(message.text());
      });
      page.on("pageerror", (error) => consoleErrors.push(error.message));

      await page.goto("/");
      await expect(
        page.getByRole("button", { name: theme === "light" ? "Dark theme" : "Light theme" }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: "A better trip starts with a good crew." }),
      ).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-landing.png`);

      await page.goto("/login");
      await expect(page.getByRole("heading", { name: "Log in to Atlas Crew" })).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-login.png`);

      await page.goto("/signup");
      await expect(page.getByRole("heading", { name: "Create an account" })).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-signup.png`);

      await page.goto("/dev/styleguide");
      await expect(page.getByRole("heading", { name: "Atlas Crew styleguide" })).toBeVisible();

      await installTripMocks(context, () => dashboardMode);
      await page.goto("/trips");
      await expect(page).toHaveURL(/\/login\?next=/);
      await page.getByLabel("Email").fill(authUser.email);
      await page.getByLabel("Password").fill("Visual-test-password-42");
      await page.getByRole("button", { name: "Log in" }).click();
      await expect(page).toHaveURL(/\/trips$/);
      await expect(
        page.getByRole("heading", { name: /journal starts with a destination/i }),
      ).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-dashboard-empty.png`);

      dashboardMode = "populated";
      await page.reload();
      await expect(page.getByRole("heading", { name: "Goa" })).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-dashboard-populated.png`);
      await page.getByRole("button", { name: "Delete trip to Goa" }).click();
      await expect(page.getByRole("dialog", { name: "Delete this saved trip?" })).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-delete-dialog.png`);
      await page.getByRole("button", { name: "Keep trip" }).click();

      await page.goto("/trips/new");
      await expect(
        page.getByRole("heading", { name: "Where would you like to go?" }),
      ).toBeVisible();
      await assertNoHorizontalOverflow(page);
      const undersized = await page
        .locator("form input, form select, form textarea, form button")
        .evaluateAll((controls) =>
          controls
            .filter((control) => {
              const style = getComputedStyle(control);
              return style.display !== "none" && style.visibility !== "hidden";
            })
            .map((control) => ({
              label:
                control.getAttribute("aria-label") ??
                control.id ??
                control.textContent?.trim() ??
                control.tagName,
              width: control.getBoundingClientRect().width,
            }))
            .filter((control) => control.width < 80),
        );
      expect(undersized, `form controls under 80px at ${width}px`).toEqual([]);
      const amountBox = await page.getByLabel("Total budget").boundingBox();
      expect(amountBox?.width).toBeGreaterThanOrEqual(160);
      await saveScreenshot(page, `${theme}-${width}-planner.png`);

      await page.goto("/trips/live");
      await expect(page.getByText("Flight specialist")).toBeVisible();
      await expect(page.getByText("₹12,000.00", { exact: false }).first()).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-live-trip.png`);

      await page.goto("/trips/finished");
      await expect(page.getByRole("heading", { name: "Your journey" })).toBeVisible();
      await expect(page.getByText("Demo data").first()).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-finished-plan.png`);
      await assertNoNextErrorOverlay(page);
      expect(consoleErrors, `${theme} theme at ${width}px`).toEqual([]);
      await context.close();
    }
  }
});

test("a second 401 redirects to collapsed verification details in development", async ({
  page,
}) => {
  let attempts = 0;
  await page.route(`${authOrigin}/api/trips**`, async (route) => {
    attempts += 1;
    await route.fulfill({
      status: 401,
      headers: { "Access-Control-Allow-Origin": "*" },
      json: {
        error: {
          code: "unauthorized",
          message: "A valid bearer token is required.",
          details: [{ reason: attempts === 1 ? "expired" : "jwks_fetch_failed" }],
        },
      },
    });
  });
  await page.goto("/login?next=%2Ftrips");
  await page.getByLabel("Email").fill(authUser.email);
  await page.getByLabel("Password").fill(crypto.randomUUID());
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL(/\/login\?.*reason=jwks_fetch_failed/);
  expect(attempts).toBe(2);
  const reason = page.getByText(/Verification failed with reason code jwks_fetch_failed/);
  await expect(reason).toBeHidden();
  await page.getByText("Technical details (development only)").click();
  await expect(reason).toBeVisible();
  await assertNoNextErrorOverlay(page);
});

async function assertNoHorizontalOverflow(page: Page): Promise<void> {
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(
    dimensions.content,
    `horizontal overflow ${dimensions.content}px > ${dimensions.viewport}px`,
  ).toBeLessThanOrEqual(dimensions.viewport);
}

async function assertNoNextErrorOverlay(page: Page): Promise<void> {
  const visible = await page.locator("nextjs-portal").evaluateAll((portals) =>
    portals.some((portal) => {
      const root = (portal as HTMLElement).shadowRoot;
      return Boolean(root?.querySelector("[data-nextjs-dialog]"));
    }),
  );
  expect(visible, "Next.js error overlay should not be visible").toBe(false);
}

async function saveScreenshot(page: Page, name: string): Promise<void> {
  await assertNoNextErrorOverlay(page);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await page.mouse.move(-1, -1);
  await page.screenshot({
    path: `${screenshotDirectory}/${name}`,
    fullPage: true,
    animations: "disabled",
  });
}

async function installTripMocks(
  context: BrowserContext,
  dashboardMode: () => "empty" | "populated",
): Promise<void> {
  await context.route(`${authOrigin}/api/trips**`, async (route) => {
    const url = new URL(route.request().url());
    const headers = { "Access-Control-Allow-Origin": "*", "Content-Type": "application/json" };
    if (url.pathname === "/api/trips" && route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        headers,
        body: JSON.stringify({
          items: dashboardMode() === "populated" ? [savedTrip] : [],
          offset: 0,
          limit: 12,
        }),
      });
      return;
    }
    if (url.pathname === "/api/trips/saved-1" && route.request().method() === "DELETE") {
      await route.fulfill({ status: 204, headers });
      return;
    }
    if (url.pathname === "/api/trips/live/stream") {
      const event = (
        seq: number,
        agent: string,
        eventType: string,
        message: string,
        payload: Record<string, unknown> = {},
      ) =>
        JSON.stringify({
          trip_id: "live",
          seq,
          run_seq: seq,
          agent,
          event_type: eventType,
          revision_no: 0,
          message,
          payload,
        });
      const stream = [
        `id: 1\nevent: agent_started\ndata: ${event(1, "flight", "agent_started", "Comparing the flight options.")}\n\n`,
        `id: 2\nevent: budget_checked\ndata: ${event(
          2,
          "budget",
          "budget_checked",
          "Budget checked.",
          {
            currency: "INR",
            total_minor: 1_200_000,
            budget_minor: 2_900_000,
            overrun_minor: 0,
            remaining_minor: 1_700_000,
            within_budget: true,
            flights_minor: 1_200_000,
            stay_minor: 0,
            activities_minor: 0,
            daily_living_minor: 0,
            allocation: {
              flights_minor: 1_300_000,
              stay_minor: 1_000_000,
              activities_minor: 300_000,
              daily_living_floor_minor: 300_000,
            },
          },
        )}\n\n`,
      ].join("");
      await route.fulfill({
        status: 200,
        headers: { ...headers, "Content-Type": "text/event-stream", "Cache-Control": "no-cache" },
        body: stream,
      });
      return;
    }
    if (url.pathname === "/api/trips/live") {
      await route.fulfill({
        status: 200,
        headers,
        body: JSON.stringify({ trip_id: "live", status: "running", final_plan: null }),
      });
      return;
    }
    if (url.pathname === "/api/trips/finished") {
      await route.fulfill({
        status: 200,
        headers,
        body: JSON.stringify(finishedTrip),
      });
      return;
    }
    await route.fulfill({
      status: 404,
      headers,
      body: JSON.stringify({ error: { code: "not_found", message: "Not found." } }),
    });
  });
}

function createVisualJwt(privateKey: string, anonymous = false): string {
  const user = anonymous ? guestUser : authUser;
  const now = Math.floor(Date.now() / 1000);
  const encode = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const header = encode({ alg: "RS256", kid: signingKeyId, typ: "JWT" });
  const payload = encode({
    iss: `${authOrigin}/auth/v1`,
    aud: "authenticated",
    role: "authenticated",
    sub: user.id,
    email: user.email,
    is_anonymous: anonymous,
    iat: now,
    exp: now + 3600,
    session_id: "c2222222-2222-4222-8222-222222222222",
    app_metadata: authUser.app_metadata,
    user_metadata: authUser.user_metadata,
  });
  const input = `${header}.${payload}`;
  const signature = sign("RSA-SHA256", Buffer.from(input), createPrivateKey(privateKey)).toString(
    "base64url",
  );
  return `${input}.${signature}`;
}

const savedTrip = {
  trip_id: "saved-1",
  origin: "Bengaluru",
  destination: "Goa",
  start_date: "2027-01-10",
  end_date: "2027-01-14",
  status: "completed",
  budget_minor: 2_900_000,
  total_cost_minor: 2_750_000,
  currency: "INR",
  created_at: "2026-12-25T12:00:00Z",
};

const finishedPlan = {
  trip_id: "finished",
  status: "completed",
  currency: "INR",
  summary: "Four nights of coast, food, and unhurried time.",
  revision_count: 0,
  selected_flight: {
    id: "flight-1",
    airline: "Atlas Air",
    flight_number: "AT 204",
    origin: "Bengaluru",
    destination: "Goa",
    depart_at: "2027-01-10T08:30:00",
    arrival_at: "2027-01-10T10:00:00",
    return_at: "2027-01-14T18:30:00",
    return_arrival_at: "2027-01-14T20:00:00",
    departure_timezone: "Asia/Kolkata",
    destination_timezone: "Asia/Kolkata",
    stops: 0,
    duration_minutes: 90,
    cabin_class: "economy",
    price_minor: 1_200_000,
    currency: "INR",
    tier: "mid",
    is_refundable: false,
    source: "mock",
  },
  selected_stay: {
    id: "stay-1",
    name: "Casa Verde",
    stay_type: "boutique",
    neighborhood: "Panjim",
    lat: 15.49,
    lon: 73.83,
    rating: 4.5,
    nightly_rate_minor: 400_000,
    total_price_minor: 1_600_000,
    currency: "INR",
    amenities: [],
    tier: "mid",
    source: "mock",
  },
  day_plans: [
    {
      day_index: 1,
      date: "2027-01-10",
      timezone: "Asia/Kolkata",
      theme: "Arrival & Local Settling In",
      day_cost_minor: 25_000,
      items: [
        {
          candidate_id: "activity-1",
          name: "Fontainhas heritage walk",
          category: "culture",
          neighborhood: "Fontainhas",
          lat: 15.498,
          lon: 73.831,
          slot: "afternoon",
          start_time: "15:00",
          end_time: "16:30",
          duration_minutes: 90,
          cost_minor: 25_000,
          notes: "Explore the old quarter.",
          source: "mock",
        },
      ],
    },
  ],
  budget_report: {
    currency: "INR",
    flights_minor: 1_200_000,
    stay_minor: 1_600_000,
    activities_minor: 25_000,
    daily_living_minor: 75_000,
    total_minor: 2_900_000,
    budget_minor: 3_500_000,
    overrun_minor: 0,
    remaining_minor: 600_000,
    within_budget: true,
    per_category_slack: { flights: 100_000 },
  },
  feasibility: {
    feasible: true,
    floor_cost_minor: 2_000_000,
    min_flight_minor: 1_000_000,
    min_stay_minor: 700_000,
    min_activity_minor: 0,
    min_daily_living_minor: 300_000,
    shortfall_minor: 0,
    tight_budget: false,
    suggestions: [],
  },
  revision_history: [],
  warnings: [],
  suggestions: [],
};

const finishedTrip = {
  trip_id: "finished",
  status: "completed",
  final_plan: finishedPlan,
};
