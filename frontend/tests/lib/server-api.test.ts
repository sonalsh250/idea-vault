// @vitest-environment node
/**
 * lib/server-api.ts — the server-side fetch wrapper every BFF route uses:
 * one silent refresh on 401, one retry, never a loop, and only one refresh
 * in flight even when many requests expire at once.
 */
import { NextResponse } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { callOf, fakeCookieStore, mockFetch, setCookies } from "../helpers";

const store = vi.hoisted(() => ({ current: null as unknown }));
vi.mock("next/headers", () => ({ cookies: async () => store.current }));

import { apiFetch, applyNewToken } from "@/lib/server-api";

beforeEach(() => {
  store.current = fakeCookieStore({ access_token: "old-access", refresh_token: "ref-1" });
});

const ok = (data: unknown = { ok: true }) => Response.json(data);
const unauthorized = () => new Response(null, { status: 401 });
const authHeader = (init: RequestInit) => (init.headers as Record<string, string>).Authorization;

describe("apiFetch", () => {
  it("sends the access token and keeps the caller's headers", async () => {
    const fetchMock = mockFetch(ok());
    const { response, newAccessToken } = await apiFetch("/ideas/list", { headers: { "X-Trace": "t1" } });
    expect(response.status).toBe(200);
    expect(newAccessToken).toBeNull();
    const [url, init] = callOf(fetchMock, 0);
    expect(url).toBe("http://backend.test/api/ideas/list");
    expect(authHeader(init)).toBe("Bearer old-access");
    expect((init.headers as Record<string, string>)["X-Trace"]).toBe("t1");
  });

  it("on 401: refreshes once, retries once with the new token, and reports it", async () => {
    const fetchMock = mockFetch(unauthorized(), Response.json({ access_token: "new-access" }), ok({ items: [] }));
    const { response, newAccessToken } = await apiFetch("/ideas/list");
    expect(response.status).toBe(200);
    expect(newAccessToken).toBe("new-access");
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const [refreshUrl, refreshInit] = callOf(fetchMock, 1);
    expect(refreshUrl).toBe("http://backend.test/api/auth/refresh");
    expect((refreshInit.headers as Record<string, string>).Cookie).toBe("refresh_token=ref-1");
    expect(authHeader(callOf(fetchMock, 2)[1])).toBe("Bearer new-access");
  });

  it("never loops: a second 401 after the retry is returned as-is", async () => {
    const fetchMock = mockFetch(unauthorized(), Response.json({ access_token: "new-access" }), unauthorized());
    const { response } = await apiFetch("/ideas/list");
    expect(response.status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("returns the 401 without a refresh attempt when there is no refresh cookie", async () => {
    store.current = fakeCookieStore({ access_token: "old-access" });
    const fetchMock = mockFetch(unauthorized());
    const { response, newAccessToken } = await apiFetch("/ideas/list");
    expect(response.status).toBe(401);
    expect(newAccessToken).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["the backend rejects the refresh token", new Response(null, { status: 401 })],
    ["the backend is unreachable", new TypeError("fetch failed")],
  ])("returns the original 401 (no crash) when %s", async (_why, refreshOutcome) => {
    const fetchMock = mockFetch(unauthorized(), refreshOutcome);
    const { response, newAccessToken } = await apiFetch("/ideas/list");
    expect(response.status).toBe(401);
    expect(newAccessToken).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(2); // no retry without a new token
  });

  it("fires only ONE refresh when several requests expire at the same time", async () => {
    let refreshCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit = {}) => {
        if (url.endsWith("/auth/refresh")) {
          refreshCalls += 1;
          await new Promise((r) => setTimeout(r, 10));
          return Response.json({ access_token: "new-access" });
        }
        return authHeader(init) === "Bearer new-access" ? ok() : unauthorized();
      }),
    );
    const results = await Promise.all([apiFetch("/a"), apiFetch("/b"), apiFetch("/c")]);
    expect(results.map((r) => r.response.status)).toEqual([200, 200, 200]);
    expect(refreshCalls).toBe(1);
  });
});

describe("applyNewToken", () => {
  it("sets the refreshed token as an httpOnly cookie", () => {
    const res = NextResponse.json({});
    applyNewToken(res, "new-access");
    expect(setCookies(res)[0]).toMatch(/^access_token=new-access;.*max-age=900.*httponly.*samesite=lax/);
  });

  it("does nothing when there was no refresh", () => {
    const res = NextResponse.json({});
    applyNewToken(res, null);
    expect(setCookies(res)).toEqual([]);
  });
});
