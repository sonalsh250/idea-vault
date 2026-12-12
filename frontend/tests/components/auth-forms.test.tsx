/**
 * Login and signup forms: client-side validation, and showing the backend's
 * own error messages (including validation lists) to the user.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, useSearchParams: () => new URLSearchParams() }));

const apiPost = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ default: { post: apiPost } }));

import LoginForm from "@/components/auth/LoginForm";
import SignupForm from "@/components/auth/SignupForm";

beforeEach(() => {
  router.push.mockReset();
  apiPost.mockReset();
});

const submit = (container: HTMLElement) => userEvent.click(container.querySelector('button[type="submit"]')!);

function mockLoginResponse(status: number, body: unknown) {
  const fetchMock = vi.fn(async () => Response.json(body, { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

// ── Login ───────────────────────────────────────────────────────────────────
describe("LoginForm", () => {
  it("validates before calling the server", async () => {
    const fetchMock = mockLoginResponse(200, { ok: true });
    const { container } = render(<LoginForm />);
    await submit(container);
    expect(await screen.findByText("Email is required")).toBeInTheDocument();
    expect(screen.getByText("Password is required")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("logs in through the BFF route and goes to the dashboard", async () => {
    const fetchMock = mockLoginResponse(200, { ok: true });
    const { container } = render(<LoginForm />);
    await userEvent.type(screen.getByPlaceholderText("Email"), "a@example.com");
    await userEvent.type(screen.getByPlaceholderText("Password"), "Pw-12345");
    await submit(container);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/login",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ email: "a@example.com", password: "Pw-12345" }) }),
    );
    await vi.waitFor(() => expect(router.push).toHaveBeenCalledWith("/dashboard"));
  });

  it("shows the server's message on wrong credentials and stays on the page", async () => {
    mockLoginResponse(401, { detail: "Invalid credentials" });
    const { container } = render(<LoginForm />);
    await userEvent.type(screen.getByPlaceholderText("Email"), "a@example.com");
    await userEvent.type(screen.getByPlaceholderText("Password"), "wrong");
    await submit(container);
    expect(await screen.findByText("Invalid credentials")).toBeInTheDocument();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("offers to resend the verification email when the account is not verified", async () => {
    mockLoginResponse(403, { detail: "Please verify your email address before logging in." });
    const { container } = render(<LoginForm />);
    await userEvent.type(screen.getByPlaceholderText("Email"), "a@example.com");
    await userEvent.type(screen.getByPlaceholderText("Password"), "Pw-12345");
    await submit(container);
    expect(await screen.findByText("Resend verification email")).toBeInTheDocument();
  });

  it("shows a friendly message when the network fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("fetch failed"))));
    const { container } = render(<LoginForm />);
    await userEvent.type(screen.getByPlaceholderText("Email"), "a@example.com");
    await userEvent.type(screen.getByPlaceholderText("Password"), "Pw-12345");
    await submit(container);
    expect(await screen.findByText("Something went wrong. Please try again.")).toBeInTheDocument();
  });
});

// ── Signup ──────────────────────────────────────────────────────────────────
async function fillSignup(email: string, password: string, confirm = password) {
  await userEvent.type(screen.getByPlaceholderText("Email address"), email);
  await userEvent.type(screen.getByPlaceholderText("Password"), password);
  await userEvent.type(screen.getByPlaceholderText("Confirm Password"), confirm);
}

describe("SignupForm", () => {
  it.each([
    ["short1A", "Password must be at least 8 characters"],
    ["lowercase1", "Password must contain at least one uppercase letter"],
    ["NoNumbers", "Password must contain at least one number"],
  ])("rejects the weak password %s before calling the server", async (password, message) => {
    const { container } = render(<SignupForm />);
    await fillSignup("a@example.com", password);
    await submit(container);
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(apiPost).not.toHaveBeenCalled();
  });

  it("requires the two passwords to match", async () => {
    const { container } = render(<SignupForm />);
    await fillSignup("a@example.com", "Strong-pass1", "Strong-pass2");
    await submit(container);
    expect(apiPost).not.toHaveBeenCalled();
  });

  it("registers and shows the check-your-email screen", async () => {
    apiPost.mockResolvedValue({ data: {} });
    const { container } = render(<SignupForm />);
    await fillSignup("a@example.com", "Strong-pass1");
    await submit(container);
    expect(apiPost).toHaveBeenCalledWith("/auth/register", { email: "a@example.com", password: "Strong-pass1" });
    expect(await screen.findByText("Check your email!")).toBeInTheDocument();
  });

  it("shows the backend's validation messages (e.g. the 72-byte password limit)", async () => {
    apiPost.mockRejectedValue({
      response: { data: { detail: [{ msg: "Value error, Password must be at most 72 bytes (about 72 characters)" }] } },
    });
    const { container } = render(<SignupForm />);
    await fillSignup("a@example.com", "Strong-pass1");
    await submit(container);
    expect(await screen.findByText(/at most 72 bytes/)).toBeInTheDocument();
  });

  it("shows the backend's message when the email is taken", async () => {
    apiPost.mockRejectedValue({ response: { data: { detail: "Email already registered" } } });
    const { container } = render(<SignupForm />);
    await fillSignup("a@example.com", "Strong-pass1");
    await submit(container);
    expect(await screen.findByText("Email already registered")).toBeInTheDocument();
  });
});
