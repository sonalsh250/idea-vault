import { execSync } from "node:child_process";
import path from "node:path";

import { test as base, expect, type APIRequestContext, type Page } from "@playwright/test";

const REPO_ROOT = path.resolve(__dirname, "..", "..");
export const COMPOSE = `docker compose -f "${path.join(REPO_ROOT, "docker-compose.e2e.yml")}"`;
export const BACKEND_API = "http://localhost:8100/api";
export const PASSWORD = "Journey-pass1"; // gitleaks:allow — fake password for throwaway E2E accounts only

/**
 * Every journey fails if the browser reports an error: an uncaught exception
 * or a console error (this is how the earlier hydration-mismatch bug showed up).
 */
export const test = base.extend<{ cleanRateLimits: void; browserErrors: string[] }>({
  /**
   * Each journey starts from clean rate-limit counters (only on the throwaway
   * E2E stack), so repeated runs never trip the brute-force limits. The limits
   * stay fully active within a journey.
   */
  cleanRateLimits: [
    async ({}, use) => {
      if (!process.env.E2E_BASE_URL) {
        execSync(`${COMPOSE} exec -T e2e-redis redis-cli FLUSHDB`, { stdio: "ignore" });
      }
      await use();
    },
    { auto: true },
  ],
  browserErrors: [
    async ({ page }, use) => {
      const errors: string[] = [];
      page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
      page.on("console", (msg) => {
        if (msg.type() === "error") errors.push(`console: ${msg.text()}`);
      });
      await use(errors);
      expect(errors, "the browser reported errors during this journey").toEqual([]);
    },
    { auto: true },
  ],
});
export { expect };

let counter = 0;
export const uniqueEmail = (label: string) => `e2e-${label}-${Date.now()}-${++counter}@example.com`;

/** The "inbox": the backend logs the verification link when it cannot send real email. */
export async function verificationLink(email: string): Promise<string> {
  for (let attempt = 0; attempt < 20; attempt++) {
    const log = execSync(`${COMPOSE} logs --no-log-prefix backend`, { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
    const lines = log.split("\n");
    const start = lines.findLastIndex((l) => l.includes(`send_verification_email triggered for ${email}`));
    if (start !== -1) {
      const match = lines.slice(start).join("\n").match(/verify URL: (\S+)/);
      if (match) return match[1];
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`no verification link logged for ${email}`);
}

/** Create and verify an account through the real API (used by journeys that are not about signup). */
export async function createVerifiedUser(request: APIRequestContext, label: string) {
  const email = uniqueEmail(label);
  const res = await request.post(`${BACKEND_API}/auth/register`, { data: { email, password: PASSWORD } });
  expect(res.status(), await res.text()).toBe(201);
  const link = new URL(await verificationLink(email));
  const verify = await request.get(`${BACKEND_API}/auth/verify-email?token=${link.searchParams.get("token")}`);
  expect(verify.status()).toBe(200);
  return { email, password: PASSWORD };
}

export async function logInThroughTheForm(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByPlaceholder("Email").fill(email);
  await page.getByPlaceholder("Password").fill(password);
  await page.locator('button[type="submit"]').click();
  await expect(page).toHaveURL(/\/dashboard$/);
}
