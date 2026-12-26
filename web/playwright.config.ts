import { defineConfig, devices } from "@playwright/test";

const env = {
  LLM_MODE: "fake",
  ANTHROPIC_API_KEY: "",
  DATABASE_URL: "sqlite:///var/e2e/app.db",
  WORK_DIR: "var/e2e/work",
  DEMO_DIR: "var/e2e/inbox",
  CARRIER_DIR: "var/e2e/data/carrier",
};

export default defineConfig({
  testDir: "./e2e",
  timeout: 180_000,
  use: { baseURL: "http://127.0.0.1:3100", trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command:
        ".venv/bin/python web/e2e/prepare.py && .venv/bin/uvicorn app.api.main:app --port 8100",
      cwd: "..",
      env,
      url: "http://127.0.0.1:8100/api/health",
      timeout: 180_000,
      reuseExistingServer: false,
    },
    {
      command: "npm run build && npx next start --hostname 127.0.0.1 --port 3100",
      env: { API_URL: "http://127.0.0.1:8100" },
      url: "http://127.0.0.1:3100",
      timeout: 180_000,
      reuseExistingServer: false,
    },
  ],
});
