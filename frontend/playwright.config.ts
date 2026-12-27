import { defineConfig, devices } from "@playwright/test";

const realAuthFlow = process.env.E2E_REAL_AUTH === "1";
const testPort = 3010;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 10_000 },
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: `http://localhost:${testPort}`,
    headless: true,
    screenshot: "off",
  },
  webServer: {
    command: `npm.cmd run dev -- --hostname 127.0.0.1 --port ${testPort}`,
    url: `http://127.0.0.1:${testPort}`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      NEXT_PUBLIC_API_BASE_URL: "http://127.0.0.1:8000",
      ATLAS_NEXT_DIST_DIR: "node_modules/.cache/atlas-next-e2e",
      ...(realAuthFlow
        ? {}
        : {
            NEXT_PUBLIC_SUPABASE_URL: "http://127.0.0.1:54321",
            NEXT_PUBLIC_SUPABASE_ANON_KEY: "visual-test-anon-key",
          }),
    },
  },
});
