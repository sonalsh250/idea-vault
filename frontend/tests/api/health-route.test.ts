// @vitest-environment node
/**
 * GET /api/health: tells the post-deploy smoke job (.github/workflows/cd.yml)
 * which commit the live frontend is running. Render sets RENDER_GIT_COMMIT on
 * every deploy. It must be read per request, never baked in at build time,
 * or the response would describe the build machine instead of the deploy.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import * as healthRoute from "@/app/api/health/route";

const SHA = "1b6793c0123456789abcdef0123456789abcdef0";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("GET /api/health", () => {
  it("reports the commit Render is running", async () => {
    vi.stubEnv("RENDER_GIT_COMMIT", SHA);
    const res = await healthRoute.GET();
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ status: "ok", commit: SHA });
  });

  it("says unknown when no commit is set (local dev)", async () => {
    vi.stubEnv("RENDER_GIT_COMMIT", "");
    const res = await healthRoute.GET();
    expect(await res.json()).toEqual({ status: "ok", commit: "unknown" });
  });

  it("is rendered per request and never cached", async () => {
    expect(healthRoute.dynamic).toBe("force-dynamic");
    const res = await healthRoute.GET();
    expect(res.headers.get("cache-control")).toBe("no-store");
  });

  it("only answers GET", () => {
    expect(Object.keys(healthRoute).sort()).toEqual(["GET", "dynamic"]);
  });
});
