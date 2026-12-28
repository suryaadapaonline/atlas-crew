import { defineConfig, devices } from "@playwright/test";

const realAuthFlow = process.env.E2E_REAL_AUTH === "1";

function nextProject(name: "development" | "production", port: number) {
  const mode = name === "production" ? "start" : "dev";
  return {
    name,
    use: { baseURL: `http://localhost:${port}` },
    webServer: {
      command: `node e2e/next-server.mjs ${mode} ${port} node_modules/.cache/atlas-next-${name}.errors.log`,
      url: `http://127.0.0.1:${port}`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        NEXT_PUBLIC_API_BASE_URL: realAuthFlow ? "http://127.0.0.1:8000" : "http://127.0.0.1:54321",
        ATLAS_NEXT_DIST_DIR: `node_modules/.cache/atlas-next-e2e-${name}`,
        ...(realAuthFlow
          ? {}
          : {
              NEXT_PUBLIC_SUPABASE_URL: "http://127.0.0.1:54321",
              NEXT_PUBLIC_SUPABASE_ANON_KEY: "visual-test-anon-key",
            }),
      },
    },
  };
}

export default defineConfig({
  webServer: {
    command:
      "..\\backend\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --app-dir ../backend --host 127.0.0.1 --port 8001",
    url: "http://127.0.0.1:8001/health",
    reuseExistingServer: false,
    env: {
      REPOSITORY: "memory",
      LLM_MODE: "fake",
      SUPABASE_URL: "http://127.0.0.1:54321",
      SUPABASE_JWT_MODE: "jwks",
      API_CORS_ORIGINS:
        '["http://localhost:3010","http://127.0.0.1:3010","http://localhost:3011","http://127.0.0.1:3011"]',
    },
  },
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 10_000 },
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    headless: true,
    screenshot: "off",
  },
  projects: [
    nextProject("development", 3010),
    ...(realAuthFlow ? [] : [{ ...nextProject("production", 3011), grep: /protected routes/ }]),
  ],
});
