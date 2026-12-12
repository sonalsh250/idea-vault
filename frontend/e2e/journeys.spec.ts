/**
 * Four end-to-end journeys through the real app in a real browser:
 * frontend + backend + Postgres + Redis + MongoDB, nothing faked except that
 * the backend cannot reach the internet (no email, AI or image providers).
 */
import { createVerifiedUser, expect, logInThroughTheForm, test, uniqueEmail, verificationLink, PASSWORD } from "./helpers";

// Journeys create accounts and data, so they only ever run on the throwaway E2E stack.
test.skip(!!process.env.E2E_BASE_URL, "journeys never run against a real deployment");

test("journey 1: sign up, verify email, log in, log out", async ({ page }) => {
  // A logged-out visitor cannot open the dashboard.
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login\?next=%2Fdashboard$/);

  // Sign up.
  const email = uniqueEmail("signup");
  await page.goto("/signup");
  await page.getByPlaceholder("Email address").fill(email);
  await page.getByPlaceholder("Password", { exact: true }).fill(PASSWORD);
  await page.getByPlaceholder("Confirm Password").fill(PASSWORD);
  await page.locator('button[type="submit"]').click();
  await expect(page.getByText("Check your email!")).toBeVisible();

  // Open the link from the "email".
  await page.goto(await verificationLink(email));
  await expect(page.getByText("Email Verified!")).toBeVisible();
  await page.getByRole("link", { name: "Go to Login" }).click();

  // Log in, then log out.
  await page.getByPlaceholder("Email").fill(email);
  await page.getByPlaceholder("Password").fill(PASSWORD);
  await page.locator('button[type="submit"]').click();
  await expect(page).toHaveURL(/\/dashboard$/);

  await page.getByRole("button", { name: "Log out" }).first().click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login\?next=%2Fdashboard$/);
});

test("journey 2: create an idea, edit it, add and remove a task, delete it", async ({ page, request }) => {
  const user = await createVerifiedUser(request, "ideas");
  await logInThroughTheForm(page, user.email, user.password);

  // Create.
  await page.goto("/dashboard/ideas/new");
  await page.getByPlaceholder("Give your idea a memorable name...").fill("Meal prep planner");
  await page.getByPlaceholder(/Distil your idea/).fill("Plan a week of meals in ten minutes.");
  await page.locator('button[type="submit"]').click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await page.getByText("Meal prep planner").first().click();
  await expect(page).toHaveURL(/\/dashboard\/ideas\/[a-f0-9]{24}$/);

  // Edit.
  await page.getByRole("button", { name: "Edit" }).click();
  await page.locator('input[name="title"]').fill("Smart meal prep planner");
  await page.getByRole("button", { name: "Save Changes" }).click();
  await expect(page.getByRole("heading", { name: "Smart meal prep planner" })).toBeVisible();

  // Add and remove a task.
  await page.getByRole("button", { name: "Add task" }).click();
  await page.getByPlaceholder("Task title…").fill("List 20 favourite recipes");
  await page.getByPlaceholder("Task title…").press("Enter");
  await expect(page.getByText("List 20 favourite recipes")).toBeVisible();
  await page.getByRole("button", { name: "Delete task" }).first().click();
  await expect(page.getByText("List 20 favourite recipes")).toHaveCount(0);

  // Delete, with confirmation.
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog.getByText("Delete this idea?")).toBeVisible();
  await dialog.getByRole("button", { name: /delete/i }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByText("Smart meal prep planner")).toHaveCount(0);
});

test("journey 3: an expired login is renewed silently", async ({ page, context, request }) => {
  const user = await createVerifiedUser(request, "refresh");
  await logInThroughTheForm(page, user.email, user.password);
  expect((await context.cookies()).some((c) => c.name === "access_token")).toBe(true);

  // Simulate the 15-minute access token expiring; only the refresh cookie remains.
  await context.clearCookies({ name: "access_token" });
  await page.goto("/dashboard");

  await expect(page).toHaveURL(/\/dashboard$/); // not bounced to /login
  const after = (await context.cookies()).find((c) => c.name === "access_token");
  expect(after?.value).toBeTruthy();
  expect(after?.httpOnly).toBe(true); // re-issued by the server, invisible to page scripts
});

test("journey 4: agent proposals can be accepted and rejected", async ({ page, request }) => {
  const user = await createVerifiedUser(request, "agent");
  await logInThroughTheForm(page, user.email, user.password);
  await page.goto("/dashboard/agent-preview");

  // Before/after diff is shown before anything is applied.
  await expect(page.getByText("The Ultimate College Wardrobe Guide")).toBeVisible();

  const accept = page.getByRole("button", { name: "Accept" }).first();
  await accept.click();
  await expect(page.getByRole("button", { name: "Applying..." })).toBeDisabled();
  await expect(page.getByText("Changes applied successfully")).toBeVisible();

  await page.getByRole("button", { name: "Reject" }).first().click();
  await expect(page.getByText("Change rejected - nothing modified")).toBeVisible();
});
