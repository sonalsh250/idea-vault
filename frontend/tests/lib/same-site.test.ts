// @vitest-environment node
/** lib/same-site.ts — the BUG-007 guard for routes that set login cookies. */
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { rejectCrossSite } from "@/lib/same-site";

function post(headers: Record<string, string>, url = "http://localhost:3000/api/auth/login") {
  return new NextRequest(url, { method: "POST", headers, body: "{}" });
}

const statusOf = (req: NextRequest) => rejectCrossSite(req)?.status ?? "allowed";

describe("rejectCrossSite", () => {
  it.each([
    ["same-origin JSON", { "content-type": "application/json", origin: "http://localhost:3000", host: "localhost:3000" }],
    ["JSON with a charset", { "content-type": "application/json; charset=utf-8", origin: "http://localhost:3000", host: "localhost:3000" }],
    ["JSON without an Origin header (non-browser client)", { "content-type": "application/json" }],
  ])("allows %s", (_name, headers) => {
    expect(statusOf(post(headers))).toBe("allowed");
  });

  it.each([
    ["text/plain (hidden HTML form)", "text/plain"],
    ["url-encoded form", "application/x-www-form-urlencoded"],
    ["multipart form", "multipart/form-data; boundary=x"],
    ["no content type", ""],
  ])("refuses %s with 415", (_name, contentType) => {
    const headers: Record<string, string> = { origin: "http://localhost:3000", host: "localhost:3000" };
    if (contentType) headers["content-type"] = contentType;
    expect(statusOf(post(headers))).toBe(415);
  });

  it.each([
    ["another website", "https://evil.example"],
    ["a look-alike host", "http://localhost:3000.evil.example"],
    ['an opaque "null" origin (sandboxed iframe)', "null"],
  ])("refuses JSON from %s with 403", (_name, origin) => {
    expect(statusOf(post({ "content-type": "application/json", origin, host: "localhost:3000" }))).toBe(403);
  });

  it("behind a proxy, compares against the public host in X-Forwarded-Host", () => {
    const behindProxy = {
      "content-type": "application/json",
      host: "10.0.0.5:10000", // internal address the proxy connects to
      "x-forwarded-host": "www.idea-vault.example",
    };
    expect(statusOf(post({ ...behindProxy, origin: "https://www.idea-vault.example" }))).toBe("allowed");
    expect(statusOf(post({ ...behindProxy, origin: "https://evil.example" }))).toBe(403);
  });
});
