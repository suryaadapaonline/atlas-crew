import { mkdir } from "node:fs/promises";
import path from "node:path";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

const viewports = [360, 768, 1280] as const;
const modes = ["light", "dark"] as const;
const screenshotDirectory = path.resolve(process.cwd(), "..", "docs", "screenshots");
const apiOrigin = "http://127.0.0.1:8000";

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
      const hydrationErrors: string[] = [];
      page.on("console", (message) => {
        if (message.type() === "error" && /hydration|server-rendered/i.test(message.text())) {
          hydrationErrors.push(message.text());
        }
      });

      await page.goto("/");
      await expect(
        page.getByRole("button", { name: theme === "light" ? "Dark theme" : "Light theme" }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: "A better trip starts with a good crew." }),
      ).toBeVisible();
      await assertNoHorizontalOverflow(page);
      await saveScreenshot(page, `${theme}-${width}-landing.png`);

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

      await installTripMocks(context);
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
      expect(hydrationErrors, `${theme} theme at ${width}px`).toEqual([]);
      await context.close();
    }
  }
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

async function saveScreenshot(page: Page, name: string): Promise<void> {
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await page.mouse.move(-1, -1);
  await page.screenshot({
    path: `${screenshotDirectory}/${name}`,
    fullPage: true,
    animations: "disabled",
  });
}

async function installTripMocks(context: BrowserContext): Promise<void> {
  await context.route(`${apiOrigin}/api/trips/**`, async (route) => {
    const url = new URL(route.request().url());
    const headers = { "Access-Control-Allow-Origin": "*", "Content-Type": "application/json" };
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
        body: JSON.stringify({
          trip_id: "finished",
          status: "completed",
          final_plan: finishedPlan,
        }),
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
