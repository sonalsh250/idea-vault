import { renderHook } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { useMounted } from "@/lib/use-mounted";

function Probe() {
  return <span>{useMounted() ? "browser" : "server"}</span>;
}

describe("useMounted", () => {
  it("is false while rendering on the server (no theme-dependent UI there)", () => {
    expect(renderToString(<Probe />)).toContain("server");
  });

  it("is true in the browser", () => {
    expect(renderHook(() => useMounted()).result.current).toBe(true);
  });
});
