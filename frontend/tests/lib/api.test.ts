/**
 * lib/api.ts — the browser axios client: on a 401 it refreshes ONCE through the
 * BFF, retries ONCE, never loops, and shares one refresh between concurrent calls.
 */
import { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import api from "@/lib/api";

type Reply = { status: number; data?: unknown };

/** Fake network for axios: answers each request from a per-URL queue of replies. */
function fakeNetwork(replies: Record<string, Reply[]>) {
  const calls: string[] = [];
  const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
    const url = config.url!;
    calls.push(url);
    const reply = replies[url]?.shift() ?? { status: 500 };
    const response = { data: reply.data ?? {}, status: reply.status, statusText: "", headers: {}, config };
    if (reply.status >= 400) {
      throw new AxiosError(`status ${reply.status}`, "ERR_BAD_RESPONSE", config, null, response);
    }
    return response;
  };
  api.defaults.adapter = adapter;
  return calls;
}

function fakeRefresh(...statuses: number[]) {
  const queue = [...statuses];
  const fn = vi.fn(async () => new Response(null, { status: queue.shift() ?? 500 }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

let originalAdapter: typeof api.defaults.adapter;
beforeEach(() => {
  originalAdapter = api.defaults.adapter;
});
afterEach(() => {
  api.defaults.adapter = originalAdapter;
});

describe("axios 401 handling", () => {
  it("refreshes once and retries the original request once", async () => {
    const calls = fakeNetwork({ "/ideas/list": [{ status: 401 }, { status: 200, data: { total: 3 } }] });
    const refresh = fakeRefresh(200);
    const res = await api.get("/ideas/list");
    expect(res.data).toEqual({ total: 3 });
    expect(refresh).toHaveBeenCalledOnce();
    expect(refresh).toHaveBeenCalledWith("/api/auth/refresh", { method: "POST" });
    expect(calls).toEqual(["/ideas/list", "/ideas/list"]);
  });

  it("never loops: a 401 on the retry is returned to the caller", async () => {
    const calls = fakeNetwork({ "/ideas/list": [{ status: 401 }, { status: 401 }] });
    const refresh = fakeRefresh(200);
    await expect(api.get("/ideas/list")).rejects.toMatchObject({ response: { status: 401 } });
    expect(refresh).toHaveBeenCalledOnce();
    expect(calls).toHaveLength(2);
  });

  it("gives up (no retry) and sends the user to /login when the refresh itself fails", async () => {
    const calls = fakeNetwork({ "/ideas/list": [{ status: 401 }] });
    const refresh = fakeRefresh(401);
    // jsdom cannot really navigate, so give the code a window whose location we can read.
    const fakeWindow = { location: { href: "http://localhost:3000/dashboard" } };
    vi.stubGlobal("window", fakeWindow);
    await expect(api.get("/ideas/list")).rejects.toMatchObject({ response: { status: 401 } });
    expect(refresh).toHaveBeenCalledOnce();
    expect(calls).toHaveLength(1);
    expect(fakeWindow.location.href).toBe("/login?error=session_expired");
  });

  it("does not try to refresh on other errors", async () => {
    fakeNetwork({ "/ideas/list": [{ status: 403 }] });
    const refresh = fakeRefresh();
    await expect(api.get("/ideas/list")).rejects.toMatchObject({ response: { status: 403 } });
    expect(refresh).not.toHaveBeenCalled();
  });

  it("shares ONE refresh between requests that expire at the same time", async () => {
    fakeNetwork({
      "/a": [{ status: 401 }, { status: 200 }],
      "/b": [{ status: 401 }, { status: 200 }],
      "/c": [{ status: 401 }, { status: 200 }],
    });
    const refresh = vi.fn(async () => {
      await new Promise((r) => setTimeout(r, 10));
      return new Response(null, { status: 200 });
    });
    vi.stubGlobal("fetch", refresh);
    const results = await Promise.all([api.get("/a"), api.get("/b"), api.get("/c")]);
    expect(results.map((r) => r.status)).toEqual([200, 200, 200]);
    expect(refresh).toHaveBeenCalledOnce();
  });
});
