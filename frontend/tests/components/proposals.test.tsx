/**
 * The agent's human-in-the-loop UI: DiffView shows before/after, ProposalCard
 * applies a change only on an explicit Accept, and never twice.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DiffView } from "@/components/agent/DiffView";
import { ProposalCard, type Proposal } from "@/components/agent/ProposalCard";

const update: Proposal = {
  proposal_type: "idea_update",
  proposal_id: "p-1",
  status: "pending",
  idea_id: "i-1",
  current_title: "Budget app",
  new_title: "AI budget coach",
  reasoning: "Clearer value",
} as Proposal;

describe("DiffView", () => {
  it("renders nothing when the value did not change", () => {
    const { container } = render(<DiffView label="Title" oldValue="Same" newValue="Same" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the old value as Before and the new value as After", () => {
    render(<DiffView label="Title" oldValue="Budget app" newValue="AI budget coach" />);
    expect(screen.getByText("Before")).toBeInTheDocument();
    expect(screen.getByText("Budget app")).toBeInTheDocument();
    expect(screen.getByText("After")).toBeInTheDocument();
    expect(screen.getByText("AI budget coach")).toBeInTheDocument();
  });

  it("shows only After for a brand-new value", () => {
    render(<DiffView label="Status" oldValue={null} newValue="exploring" />);
    expect(screen.queryByText("Before")).not.toBeInTheDocument();
    expect(screen.getByText("exploring")).toBeInTheDocument();
  });
});

describe("ProposalCard", () => {
  it("shows the proposed change and applies it only when Accept is clicked", async () => {
    const onAccept = vi.fn(async () => {});
    const onResolved = vi.fn();
    render(<ProposalCard proposal={update} onAccept={onAccept} onReject={vi.fn()} onResolved={onResolved} />);

    expect(screen.getByText("AI budget coach")).toBeInTheDocument();
    expect(onAccept).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Accept" }));
    expect(onAccept).toHaveBeenCalledWith(update);
    expect(await screen.findByText("Changes applied successfully")).toBeInTheDocument();
    expect(onResolved).toHaveBeenCalledWith("p-1", "accepted");
  });

  it("cannot be applied twice by double-clicking", async () => {
    let finish!: () => void;
    const onAccept = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    render(<ProposalCard proposal={update} onAccept={onAccept} onReject={vi.fn()} />);

    const accept = screen.getByRole("button", { name: "Accept" });
    await userEvent.click(accept);
    expect(screen.getByRole("button", { name: "Applying..." })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Applying..." }));
    finish();
    await screen.findByText("Changes applied successfully");
    expect(onAccept).toHaveBeenCalledTimes(1);
  });

  it("stays actionable if applying fails", async () => {
    const onAccept = vi.fn(async () => {
      throw new Error("network");
    });
    render(<ProposalCard proposal={update} onAccept={onAccept} onReject={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByRole("button", { name: "Accept" })).toBeEnabled();
    expect(screen.queryByText("Changes applied successfully")).not.toBeInTheDocument();
  });

  it("Reject changes nothing and says so", async () => {
    const onAccept = vi.fn();
    const onReject = vi.fn();
    render(<ProposalCard proposal={update} onAccept={onAccept} onReject={onReject} />);
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(onReject).toHaveBeenCalledWith(update);
    expect(onAccept).not.toHaveBeenCalled();
    expect(screen.getByText("Change rejected - nothing modified")).toBeInTheDocument();
  });

  it("a card restored as already accepted offers no Accept button (no duplicate apply after reload)", () => {
    render(<ProposalCard proposal={update} onAccept={vi.fn()} onReject={vi.fn()} initialStatus="accepted" />);
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });
});
