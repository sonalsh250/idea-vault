/**
 * The dashboard's data loading (components/DashboardClient.tsx):
 * - ideas sent by the server show immediately, with no loading flash;
 * - collections and the uncategorised count load into the sidebar;
 * - switching collection loads that collection's ideas, and a slow older
 *   response can never overwrite the newer one.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/dashboard",
  useSearchParams: () => new URLSearchParams(),
}));

import DashboardClient from "@/components/DashboardClient";

type ApiIdea = { _id: string; title: string; tags: string[]; status: string; priority: string; createdAt: string };

const apiIdea = (id: string, title: string): ApiIdea => ({
  _id: id,
  title,
  tags: [],
  status: "raw",
  priority: "medium",
  createdAt: "2026-12-01T00:00:00Z",
});

const serverIdea = {
  id: "s-1",
  title: "Idea from the server",
  description: "",
  tags: [],
  status: "Raw" as const,
  priority: "Medium" as const,
  createdAt: "2026-12-01T00:00:00Z",
};

/** fetch stub that answers by URL; `ideas` maps a collectionId query to a reply. */
function routeFetch(ideas: Record<string, () => Promise<Response>>) {
  const fn = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.startsWith("/api/collections")) {
      return Response.json([
        { _id: "c-1", userId: "u", name: "Side projects", emoji: "💻", color: "#0ea5e9", ideaCount: 2, createdAt: "", updatedAt: "" },
      ]);
    }
    if (url.includes("limit=1&collectionId=none")) return Response.json({ total: 3 });
    if (url.startsWith("/api/ideas/list")) {
      const key = new URL(url, "http://x").searchParams.get("collectionId") ?? "all";
      const reply = ideas[key];
      if (!reply) throw new Error(`unexpected ideas request for ${key}`);
      return reply();
    }
    throw new Error(`unexpected fetch ${url}`);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

const page = () => render(<DashboardClient ideas={[serverIdea]} userName="Sam" userId="u" />);

describe("DashboardClient data loading", () => {
  it("shows the server's ideas at once, then the refreshed list", async () => {
    let release!: (r: Response) => void;
    routeFetch({ all: () => new Promise((r) => (release = r)) });
    page();

    // Before any request has answered, the server-sent idea is already on screen.
    expect(screen.getByText("Idea from the server")).toBeInTheDocument();

    await act(async () => release(Response.json({ items: [apiIdea("a-1", "Refreshed idea")] })));
    expect(await screen.findByText("Refreshed idea")).toBeInTheDocument();
    expect(screen.queryByText("Idea from the server")).not.toBeInTheDocument();
  });

  it("loads collections and the uncategorised count into the sidebar", async () => {
    routeFetch({ all: async () => Response.json({ items: [] }) });
    page();

    expect((await screen.findAllByText("Side projects")).length).toBeGreaterThan(0);
    // "All Ideas" count = ideas in collections (2) + uncategorised (3)
    await waitFor(() => expect(screen.getAllByText("5").length).toBeGreaterThan(0));
    expect(screen.queryByText("Loading collections...")).not.toBeInTheDocument();
  });

  it("switching collection shows that collection's ideas, even if the older request answers last", async () => {
    let releaseAll!: (r: Response) => void;
    routeFetch({
      all: () => new Promise((r) => (releaseAll = r)), // slow
      none: async () => Response.json({ items: [apiIdea("n-1", "Uncategorised idea")] }),
    });
    page();

    await userEvent.click(screen.getAllByText("Uncategorised")[0]);
    expect(await screen.findByText("Uncategorised idea")).toBeInTheDocument();

    // The stale "all" reply arrives late and must be ignored.
    await act(async () => releaseAll(Response.json({ items: [apiIdea("a-9", "Stale idea")] })));
    expect(screen.queryByText("Stale idea")).not.toBeInTheDocument();
    expect(screen.getByText("Uncategorised idea")).toBeInTheDocument();
  });

  it("shows an empty list instead of crashing when loading ideas fails", async () => {
    routeFetch({ all: async () => new Response(null, { status: 500 }) });
    page();
    await waitFor(() => expect(screen.queryByText("Idea from the server")).not.toBeInTheDocument());
  });
});
