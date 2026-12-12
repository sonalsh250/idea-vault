import { vi } from "vitest";

/** A stand-in for the cookie store returned by `cookies()` from next/headers. */
export function fakeCookieStore(initial: Record<string, string> = {}) {
  const values = new Map(Object.entries(initial));
  return {
    get: (name: string) => (values.has(name) ? { name, value: values.get(name)! } : undefined),
    set: (name: string, value: string) => void values.set(name, value),
    delete: (name: string) => void values.delete(name),
  };
}

/** Replace global fetch with a mock that answers calls in order (Response or Error to throw). */
export function mockFetch(...outcomes: Array<Response | Error>) {
  const queue = [...outcomes];
  const fn = vi.fn(async (...args: unknown[]) => {
    void args; // calls are inspected through fn.mock.calls
    const next = queue.shift();
    if (next === undefined) throw new Error("unexpected extra fetch call");
    if (next instanceof Error) throw next;
    return next;
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

export type FetchCall = [string, RequestInit];
export const callOf = (fn: ReturnType<typeof mockFetch>, i: number) => fn.mock.calls[i] as unknown as FetchCall;

/** All Set-Cookie header values on a response, lower-cased for flag checks. */
export const setCookies = (res: Response) => res.headers.getSetCookie().map((c) => c.toLowerCase());
