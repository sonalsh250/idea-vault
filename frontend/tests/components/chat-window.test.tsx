/**
 * UnifiedChatWindow: reading the backend's SSE stream (including events split
 * across network chunks), the agent's JSON reply, Stop, and error states.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));

import UnifiedChatWindow from "@/components/chat/UnifiedChatWindow";

beforeAll(() => {
  // jsdom has no layout engine; the window auto-scrolls to the latest message.
  Element.prototype.scrollIntoView = vi.fn();
});
beforeEach(() => sessionStorage.clear());

const sse = (...events: object[]) => events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");

/** A text/event-stream Response delivered in the given raw chunks. */
function streamResponse(chunks: string[], signal?: AbortSignal, keepOpen = false) {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      chunks.forEach((c) => controller.enqueue(encoder.encode(c)));
      if (keepOpen) {
        // In browsers an aborted fetch rejects with a DOMException that IS an Error.
        // jsdom's DOMException lives in another JS realm (not `instanceof Error` here),
        // so use a same-realm Error named AbortError to match browser behaviour.
        const abortError = Object.assign(new Error("Aborted"), { name: "AbortError" });
        signal?.addEventListener("abort", () => controller.error(abortError));
      } else {
        controller.close();
      }
    },
  });
  return new Response(body, { headers: { "content-type": "text/event-stream" } });
}

async function send(text: string) {
  await userEvent.type(screen.getByPlaceholderText(/Ask about your ideas/), text);
  await userEvent.click(screen.getByRole("button", { name: "Send message" }));
}

describe("UnifiedChatWindow", () => {
  it("renders a streamed answer even when events are split across network chunks", async () => {
    const full = sse(
      { type: "mode", content: "rag" },
      { type: "session", content: "s-1" },
      { type: "status", content: "Searching your ideas..." },
      { type: "text", content: "You have " },
      { type: "text", content: "one idea." },
      { type: "done", content: "" },
    );
    const cut = full.indexOf("one idea") - 3; // split in the middle of a JSON event
    const fetchMock = vi.fn(async () => streamResponse([full.slice(0, cut), full.slice(cut)]));
    vi.stubGlobal("fetch", fetchMock);

    render(<UnifiedChatWindow userId="u-1" />);
    await send("what are my ideas?");

    expect(await screen.findByText(/You have one idea\./)).toBeInTheDocument();
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/ai/chat");
    expect(JSON.parse(init.body as string)).toEqual({ message: "what are my ideas?", session_id: null });
  });

  it("reuses the session id from the first reply on the next message", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(streamResponse([sse({ type: "session", content: "s-42" }, { type: "text", content: "Hi" }, { type: "done", content: "" })]))
      .mockResolvedValueOnce(streamResponse([sse({ type: "text", content: "Again" }, { type: "done", content: "" })]));
    vi.stubGlobal("fetch", fetchMock);

    render(<UnifiedChatWindow userId="u-1" />);
    await send("hello");
    await screen.findByText("Hi");
    await send("follow up");
    await screen.findByText("Again");
    const second = JSON.parse((fetchMock.mock.calls[1] as unknown as [string, RequestInit])[1].body as string);
    expect(second.session_id).toBe("s-42");
  });

  it("skips a malformed event instead of breaking the whole reply", async () => {
    const body = `data: {not json}\n\n${sse({ type: "text", content: "Still fine." }, { type: "done", content: "" })}`;
    vi.stubGlobal("fetch", vi.fn(async () => streamResponse([body])));
    render(<UnifiedChatWindow userId="u-1" />);
    await send("hi");
    expect(await screen.findByText("Still fine.")).toBeInTheDocument();
  });

  it("shows the backend's error event text", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => streamResponse([sse({ type: "error", content: "LLM is temporarily unavailable." })])),
    );
    render(<UnifiedChatWindow userId="u-1" />);
    await send("hi");
    expect(await screen.findByText("LLM is temporarily unavailable.")).toBeInTheDocument();
  });

  it("shows the rate-limit message from the backend", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ detail: "Chat limit reached. You can send 20 messages per hour." }, { status: 429 })),
    );
    render(<UnifiedChatWindow userId="u-1" />);
    await send("hi");
    expect(await screen.findByText(/Chat limit reached/)).toBeInTheDocument();
  });

  it("shows the session-expired banner on 401", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 401 })));
    render(<UnifiedChatWindow userId="u-1" />);
    await send("hi");
    expect(await screen.findByText(/Your session has expired/)).toBeInTheDocument();
  });

  it("renders agent proposals from a JSON reply", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          mode: "agent",
          message: "I prepared one suggestion.",
          session_id: "s-1",
          proposals: [
            {
              proposal_type: "idea_update",
              proposal_id: "p-1",
              status: "pending",
              idea_id: "i-1",
              current_title: "Budget app",
              new_title: "AI budget coach",
              reasoning: "Clearer",
            },
          ],
        }),
      ),
    );
    render(<UnifiedChatWindow userId="u-1" />);
    await send("improve my first idea");
    expect(await screen.findByText("I prepared one suggestion.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Accept" })).toBeInTheDocument();
    expect(screen.getByText("AI budget coach")).toBeInTheDocument();
  });

  it("Stop cancels the request and keeps the partial answer without an error", async () => {
    let signal: AbortSignal | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        signal = init.signal ?? undefined;
        return streamResponse([sse({ type: "text", content: "Partial answer" })], signal, true);
      }),
    );
    render(<UnifiedChatWindow userId="u-1" />);
    await send("tell me everything");
    await screen.findByText(/Partial answer/);

    await userEvent.click(screen.getByRole("button", { name: "Stop generating" }));
    expect(signal?.aborted).toBe(true);
    expect(await screen.findByRole("button", { name: "Send message" })).toBeInTheDocument();
    expect(screen.getByText(/Partial answer/)).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong/)).not.toBeInTheDocument();
  });

  it("keeps each user's chat history separate in the browser", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => streamResponse([sse({ type: "text", content: "Private reply" }, { type: "done", content: "" })])),
    );
    const { unmount } = render(<UnifiedChatWindow userId="alice" />);
    await send("alice secret question");
    await screen.findByText("Private reply");
    unmount();

    render(<UnifiedChatWindow userId="bob" />);
    expect(screen.queryByText("alice secret question")).not.toBeInTheDocument();
    expect(screen.queryByText("Private reply")).not.toBeInTheDocument();
  });
});
