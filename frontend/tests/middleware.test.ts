// @vitest-environment node
/**
 * The auth gatekeeper (middleware.ts): who may open /dashboard, silent refresh,
 * and keeping logged-in users away from /login and /signup.
 */
import { SignJWT } from "jose";
import { unstable_doesMiddlewareMatch } from "next/experimental/testing/server";
import { NextRequest } from "next/server";
import { describe, expect, it, vi } from "vitest";

import { config, middleware } from "@/middleware";

const secret = new TextEncoder().encode(process.env.JWT_SECRET);

async function token({ expiresIn = "15m", key = secret }: { expiresIn?: string; key?: Uint8Array } = {}) {
  return new SignJWT({ sub: "user-1" }).setProtectedHeader({ alg: "HS256" }).setExpirationTime(expiresIn).sign(key);
}

function request(path: string, cookies: Record<string, string> = {}) {
  const cookie = Object.entries(cookies)
    .map(([k, v]) => `${k}=${v}`)
    .join("; ");
  return new NextRequest(`http://localhost:3000${path}`, { headers: cookie ? { cookie } : {} });
}

const passesThrough = (res: Response) => res.headers.get("x-middleware-next") === "1";
const redirectTarget = (res: Response) => {
  const location = res.headers.get("location");
  return location ? new URL(location) : null;
};

function backendRefresh(response: Response | Error) {
  const fetchMock = vi.fn(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("protected pages (/dashboard)", () => {
  it("lets a user with a valid access token through without calling the backend", async () => {
    const fetchMock = backendRefresh(new Error("should not be called"));
    const res = await middleware(request("/dashboard", { access_token: await token() }));
    expect(passesThrough(res)).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sends a logged-out visitor to /login and remembers where they were going", async () => {
    const fetchMock = backendRefresh(new Error("should not be called"));
    const res = await middleware(request("/dashboard/ideas/42"));
    expect(res.status).toBe(307);
    const target = redirectTarget(res)!;
    expect(target.pathname).toBe("/login");
    expect(target.searchParams.get("next")).toBe("/dashboard/ideas/42");
    expect(fetchMock).not.toHaveBeenCalled(); // no refresh cookie -> no backend call
  });

  it("silently refreshes an expired session and sets a fresh httpOnly cookie", async () => {
    const fetchMock = backendRefresh(Response.json({ access_token: "new-access-token" }));
    const res = await middleware(
      request("/dashboard", { access_token: await token({ expiresIn: "-1m" }), refresh_token: "r-123" }),
    );
    expect(passesThrough(res)).toBe(true);

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://backend.test/api/auth/refresh");
    expect((init.headers as Record<string, string>).Cookie).toBe("refresh_token=r-123");

    const setCookie = res.headers.get("set-cookie")!.toLowerCase();
    expect(setCookie).toContain("access_token=new-access-token");
    expect(setCookie).toContain("httponly");
    expect(setCookie).toContain("samesite=lax");
    expect(setCookie).toContain("max-age=900");
  });

  it("redirects to /login when the refresh token is rejected", async () => {
    backendRefresh(new Response(null, { status: 401 }));
    const res = await middleware(request("/dashboard", { refresh_token: "revoked" }));
    expect(redirectTarget(res)?.pathname).toBe("/login");
  });

  it("redirects to /login instead of crashing when the backend is unreachable (cold start)", async () => {
    backendRefresh(new TypeError("fetch failed"));
    const res = await middleware(request("/dashboard", { refresh_token: "r-123" }));
    expect(redirectTarget(res)?.pathname).toBe("/login");
  });

  it("treats a token signed with another secret as invalid", async () => {
    const fetchMock = backendRefresh(new Response(null, { status: 401 }));
    const forged = await token({ key: new TextEncoder().encode("attacker-secret") });
    const res = await middleware(request("/dashboard", { access_token: forged, refresh_token: "r" }));
    expect(redirectTarget(res)?.pathname).toBe("/login");
    expect(fetchMock).toHaveBeenCalledOnce(); // fell back to refresh, which failed
  });

  it('treats an unsigned "alg: none" token as invalid', async () => {
    const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
    const unsigned = `${b64({ alg: "none", typ: "JWT" })}.${b64({ sub: "admin", exp: 9999999999 })}.`;
    backendRefresh(new Response(null, { status: 401 }));
    const res = await middleware(request("/dashboard", { access_token: unsigned }));
    expect(redirectTarget(res)?.pathname).toBe("/login");
  });
});

describe("auth pages (/login, /signup)", () => {
  it.each(["/login", "/signup"])("redirects an already logged-in user from %s to /dashboard", async (path) => {
    const res = await middleware(request(path, { access_token: await token() }));
    const target = redirectTarget(res)!;
    expect(target.pathname).toBe("/dashboard");
    expect(target.search).toBe("");
  });

  it.each(["/login", "/signup"])("shows %s to logged-out visitors", async (path) => {
    expect(passesThrough(await middleware(request(path)))).toBe(true);
  });
});

describe("where the middleware runs", () => {
  it.each([
    ["/dashboard", true],
    ["/dashboard/ideas/42", true],
    ["/login", true],
    ["/signup", true],
    ["/", false],
    ["/api/auth/login", false],
    ["/_next/static/chunk.js", false],
  ])("%s -> %s", (url, expected) => {
    expect(unstable_doesMiddlewareMatch({ config, url })).toBe(expected);
  });
});
