// @vitest-environment node
/**
 * The BFF auth routes (app/api/auth/*): they turn backend tokens into httpOnly
 * cookies on the frontend domain and must never hand a token to browser JS.
 */
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { callOf, fakeCookieStore, mockFetch, setCookies } from "../helpers";

const store = vi.hoisted(() => ({ current: null as unknown }));
vi.mock("next/headers", () => ({ cookies: async () => store.current }));

import { POST as login } from "@/app/api/auth/login/route";
import { POST as logout } from "@/app/api/auth/logout/route";
import { POST as oauthToken } from "@/app/api/auth/oauth-token/route";
import { POST as refresh } from "@/app/api/auth/refresh/route";
import { DELETE as clearSession, POST as setSession } from "@/app/api/auth/session/route";

beforeEach(() => {
  store.current = fakeCookieStore();
});

function jsonRequest(path: string, body: unknown, headers: Record<string, string> = {}) {
  return new NextRequest(`http://localhost:3000${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
}

const backendLoginOk = () =>
  new Response(JSON.stringify({ access_token: "acc-1" }), {
    status: 200,
    headers: { "content-type": "application/json", "set-cookie": "refresh_token=ref-1; HttpOnly; Path=/" },
  });

// ── /api/auth/login ─────────────────────────────────────────────────────────
describe("POST /api/auth/login", () => {
  it("sets both tokens as httpOnly cookies and returns no token in the body", async () => {
    const fetchMock = mockFetch(backendLoginOk());
    const res = await login(jsonRequest("/api/auth/login", { email: "a@example.com", password: "Pw-12345" }));

    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body).toEqual({ ok: true });
    expect(JSON.stringify(body)).not.toMatch(/acc-1|ref-1/);

    const cookies = setCookies(res);
    const access = cookies.find((c) => c.startsWith("access_token=acc-1"))!;
    const refreshC = cookies.find((c) => c.startsWith("refresh_token=ref-1"))!;
    for (const c of [access, refreshC]) {
      expect(c).toContain("httponly");
      expect(c).toContain("samesite=lax");
      expect(c).toContain("path=/");
    }
    expect(access).toContain("max-age=900");
    expect(refreshC).toContain(`max-age=${180 * 24 * 60 * 60}`);

    const [url, init] = callOf(fetchMock, 0);
    expect(url).toBe("http://backend.test/api/auth/login");
    expect(JSON.parse(init.body as string)).toEqual({ email: "a@example.com", password: "Pw-12345" });
  });

  it("passes the backend's error (status + detail) through unchanged", async () => {
    mockFetch(Response.json({ detail: "Invalid credentials" }, { status: 401 }));
    const res = await login(jsonRequest("/api/auth/login", { email: "a@example.com", password: "nope" }));
    expect(res.status).toBe(401);
    expect(await res.json()).toEqual({ detail: "Invalid credentials" });
    expect(setCookies(res)).toEqual([]);
  });

  it("refuses an upstream reply that is missing the refresh cookie", async () => {
    mockFetch(Response.json({ access_token: "acc-1" }));
    const res = await login(jsonRequest("/api/auth/login", { email: "a@example.com", password: "Pw-12345" }));
    expect(res.status).toBe(502);
    expect(setCookies(res)).toEqual([]);
  });
});

// ── /api/auth/refresh ───────────────────────────────────────────────────────
describe("POST /api/auth/refresh", () => {
  it("returns 401 without calling the backend when there is no refresh cookie", async () => {
    const fetchMock = mockFetch();
    const res = await refresh();
    expect(res.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards the refresh token as a Cookie header and sets a new access cookie", async () => {
    store.current = fakeCookieStore({ refresh_token: "ref-1" });
    const fetchMock = mockFetch(Response.json({ access_token: "acc-2" }));
    const res = await refresh();

    const [, init] = callOf(fetchMock, 0);
    expect((init.headers as Record<string, string>).Cookie).toBe("refresh_token=ref-1");
    expect(init.body).toBeUndefined(); // never in a body
    expect(await res.json()).toEqual({ ok: true });
    expect(setCookies(res)[0]).toMatch(/^access_token=acc-2;.*httponly/);
  });

  it("returns 401 and sets nothing when the backend rejects the refresh token", async () => {
    store.current = fakeCookieStore({ refresh_token: "revoked" });
    mockFetch(new Response(null, { status: 401 }));
    const res = await refresh();
    expect(res.status).toBe(401);
    expect(setCookies(res)).toEqual([]);
  });
});

// ── /api/auth/logout & /api/auth/session ────────────────────────────────────
describe("logout and session clearing", () => {
  it("revokes the refresh token on the backend and clears both cookies", async () => {
    store.current = fakeCookieStore({ refresh_token: "ref-1", access_token: "acc-1" });
    const fetchMock = mockFetch(Response.json({ message: "ok" }));
    const res = await logout();

    const [url, init] = callOf(fetchMock, 0);
    expect(url).toBe("http://backend.test/api/auth/logout");
    const headers = init.headers as Record<string, string>;
    expect(headers.Cookie).toBe("refresh_token=ref-1");
    expect(headers.Authorization).toBe("Bearer acc-1");
    expectBothCookiesCleared(res);
  });

  it("still clears the cookies when the backend is unreachable", async () => {
    store.current = fakeCookieStore({ refresh_token: "ref-1" });
    mockFetch(new TypeError("fetch failed"));
    const res = await logout();
    expect(res.status).toBe(200);
    expectBothCookiesCleared(res);
  });

  it("DELETE /api/auth/session clears both cookies", async () => {
    expectBothCookiesCleared(await clearSession());
  });

  it("POST /api/auth/session rejects a request without a token", async () => {
    const res = await setSession(jsonRequest("/api/auth/session", {}));
    expect(res.status).toBe(400);
    expect(setCookies(res)).toEqual([]);
  });
});

function expectBothCookiesCleared(res: Response) {
  const cookies = setCookies(res);
  for (const name of ["access_token", "refresh_token"]) {
    const c = cookies.find((x) => x.startsWith(`${name}=`));
    expect(c, `${name} should be cleared`).toBeDefined();
    expect(c).toMatch(/max-age=0|expires=thu, 01 jan 1970/);
  }
}

// ── Cross-site requests ─────────────────────────────────────────────────────
// A plain HTML form on another website can POST to these routes with
// enctype="text/plain" (no CORS preflight). Routes that set login cookies must
// refuse such requests, or a visitor can be silently logged into someone
// else's account ("login CSRF").
function crossSiteFormPost(path: string, body: unknown) {
  return new NextRequest(`http://localhost:3000${path}`, {
    method: "POST",
    headers: { "content-type": "text/plain", origin: "https://evil.example" },
    body: JSON.stringify(body),
  });
}

describe("cross-site requests to cookie-setting routes (regression for BUG-007)", () => {
  it("/api/auth/session refuses a cross-site form post and sets no cookie", async () => {
    const res = await setSession(crossSiteFormPost("/api/auth/session", { access_token: "attacker-token" }));
    expect(res.status).toBe(415);
    expect(setCookies(res)).toEqual([]);
  });

  it("/api/auth/login refuses a cross-site form post without contacting the backend", async () => {
    const fetchMock = mockFetch(backendLoginOk());
    const res = await login(crossSiteFormPost("/api/auth/login", { email: "attacker@example.com", password: "x" }));
    expect(res.status).toBe(415);
    expect(setCookies(res)).toEqual([]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("/api/auth/oauth-token refuses a cross-site form post without contacting the backend", async () => {
    const fetchMock = mockFetch(backendLoginOk());
    const res = await oauthToken(crossSiteFormPost("/api/auth/oauth-token", { code: "attacker-code" }));
    expect(res.status).toBe(415);
    expect(setCookies(res)).toEqual([]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses a JSON request sent from another website", async () => {
    const fetchMock = mockFetch(backendLoginOk());
    const res = await login(
      jsonRequest("/api/auth/login", { email: "attacker@example.com", password: "x" }, { origin: "https://evil.example" }),
    );
    expect(res.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("still accepts the app's own JSON request from the same origin", async () => {
    mockFetch(backendLoginOk());
    const res = await login(
      jsonRequest(
        "/api/auth/login",
        { email: "a@example.com", password: "Pw-12345" },
        { origin: "http://localhost:3000", host: "localhost:3000" },
      ),
    );
    expect(res.status).toBe(200);
    expect(setCookies(res)).toHaveLength(2);
  });
});
