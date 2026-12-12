import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end journeys against the whole app running from docker-compose.e2e.yml:
 *
 *   docker compose -f docker-compose.e2e.yml up -d --build --wait   (from the repo root)
 *   npm run test:e2e                                                (from frontend/)
 *   docker compose -f docker-compose.e2e.yml down -v
 *
 * Set E2E_BASE_URL to run the read-only smoke subset against another deployment.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false, // journeys share one throwaway backend; keep them independent but serial
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3100",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
