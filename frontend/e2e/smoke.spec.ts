/**
 * Read-only smoke check, safe to run against a live deployment after a deploy:
 *
 *   E2E_BASE_URL=https://your-site.example npm run test:smoke
 *
 * It only loads pages; it never signs up, logs in, or writes anything.
 */
import { expect, test } from "./helpers";

test("@smoke the login page loads cleanly", async ({ page }) => {
  const response = await page.goto("/login");
  expect(response?.status()).toBe(200);
  await expect(page.getByPlaceholder("Email")).toBeVisible();
  await expect(page.getByPlaceholder("Password")).toBeVisible();
});

test("@smoke the dashboard is protected", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login\?next=%2Fdashboard$/);
});
