import { defineConfig, devices } from "@playwright/test";

const apiCommand =
  "cd ../../backend && BANTAY_ENV=synthetic DATABASE_URL=sqlite+pysqlite:///./bantay.e2e.synthetic.db alembic upgrade head && BANTAY_ENV=synthetic DATABASE_URL=sqlite+pysqlite:///./bantay.e2e.synthetic.db python -m bantay.synthetic.seed && BANTAY_ENV=synthetic DATABASE_URL=sqlite+pysqlite:///./bantay.e2e.synthetic.db uvicorn bantay.api.main:app --host 127.0.0.1 --port 8000";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: "http://127.0.0.1:3000",
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
  },
  webServer: [
    {
      command: apiCommand,
      url: "http://127.0.0.1:8000/healthz",
      cwd: ".",
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: "npm run dev",
      url: "http://127.0.0.1:3000",
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
});
