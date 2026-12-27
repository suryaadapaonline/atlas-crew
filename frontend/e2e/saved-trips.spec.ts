import { expect, test } from "@playwright/test";

const email = process.env.E2E_USER_EMAIL;
const password = process.env.E2E_USER_PASSWORD;
const realAuthFlow = process.env.E2E_REAL_AUTH === "1";

test.skip(
  !realAuthFlow || !email || !password,
  "Set E2E_REAL_AUTH=1 plus E2E_USER_EMAIL and E2E_USER_PASSWORD for the live Supabase + backend flow.",
);

test("sign in, create and reload a saved trip, delete it, and sign out", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/trips");
  await expect(page).toHaveURL(/\/login\?next=/);

  await page.getByLabel("Email").fill(email!);
  await page.getByLabel("Password").fill(password!);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL("/trips");

  await page.goto("/trips/new");
  await page.getByLabel("Starting city").fill("Bengaluru");
  await page.getByLabel("Destination").fill("Goa");
  const start = new Date();
  start.setDate(start.getDate() + 14);
  const end = new Date(start);
  end.setDate(end.getDate() + 4);
  await page.getByLabel("Depart on").fill(dateInput(start));
  await page.getByLabel("Return on").fill(dateInput(end));
  await page.getByLabel("Total budget").fill("29000");
  await page.getByRole("button", { name: "Build my trip" }).click();
  await expect(page).toHaveURL(/\/trips\/[a-f\d]+$/i, { timeout: 30_000 });
  await expect(page.getByRole("heading", { name: "Your journey" })).toBeVisible({
    timeout: 120_000,
  });

  await page.goto("/trips");
  await expect(page.getByRole("heading", { name: "Goa" })).toBeVisible();
  await page.getByRole("link", { name: "Open trip" }).click();
  await expect(page.getByRole("heading", { name: "Your journey" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Your journey" })).toBeVisible();

  await page.goto("/trips");
  await page.getByRole("button", { name: "Delete trip to Goa" }).click();
  await page.getByRole("button", { name: "Delete trip" }).click();
  await expect(
    page.getByRole("heading", { name: /journal starts with a destination/i }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("link", { name: "Log in" })).toBeVisible();
});

function dateInput(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}
