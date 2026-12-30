import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { StatusChip } from "@/components/schedule/post-parts";
import { json, problem, renderWithApi } from "@/test/api";
import { scheduledPost, target } from "@/test/composer-fixtures";

import { ApprovalPanel } from "./ApprovalPanel";

vi.mock("sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));

const NOW = new Date("2026-12-18T10:00:00Z");
const waiting = scheduledPost({ status: "pending_approval", publish_at: "2026-12-20T09:00:00Z" });

function renderPanel(post = waiting, canApprove = true, handlers = {}) {
  return renderWithApi(<ApprovalPanel post={post} wid="w1" canApprove={canApprove} timeZone="Asia/Kolkata" now={NOW} />, {
    handlers,
  });
}

describe("GR-48 post approval", () => {
  it("shows the Waiting for approval chip", () => {
    render(<StatusChip post={{ status: "pending_approval" }} />);
    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
  });

  it("lets owners and admins approve a waiting post", async () => {
    const user = userEvent.setup();
    const { calls } = renderPanel(waiting, true, {
      "POST /v1/w/:wid/scheduled-posts/:id/approve": () => json({ ...waiting, status: "scheduled" }),
    });

    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve" }));

    await waitFor(() => expect(calls.some((c) => c.path === "/v1/w/w1/scheduled-posts/sp1/approve")).toBe(true));
  });

  it("hides Approve and Send back from agents", () => {
    renderPanel(waiting, false);

    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
    expect(screen.getByText(/An owner or admin will approve it/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Send back" })).toBeNull();
  });

  it("sends a post back with a note", async () => {
    const user = userEvent.setup();
    const { calls } = renderPanel(waiting, true, {
      "POST /v1/w/:wid/scheduled-posts/:id/send-back": () => json({ ...waiting, status: "draft", review_note: "Use the summer photo." }),
    });

    await user.click(screen.getByRole("button", { name: "Send back" }));
    await user.type(await screen.findByLabelText("Note (optional)"), "Use the summer photo.");
    await user.click(screen.getAllByRole("button", { name: "Send back" }).at(-1)!);

    await waitFor(() => {
      const call = calls.find((c) => c.path === "/v1/w/w1/scheduled-posts/sp1/send-back");
      expect(call?.body).toEqual({ note: "Use the summer photo." });
    });
  });

  it("offers Publish now when the post's time has passed", async () => {
    const user = userEvent.setup();
    const detail = "This post's time has passed. Pick a new time or publish it now.";
    renderPanel(waiting, true, {
      "POST /v1/w/:wid/scheduled-posts/:id/approve": () => problem(409, "conflict", detail),
    });

    await user.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
    expect(screen.getByRole("button", { name: "Publish now" })).toBeInTheDocument();
  });

  // C-247: an AI app prepared it, so nobody has answered YouTube's two questions yet.
  it.each([
    ["at its time", "2026-12-20T09:00:00Z", "Approve", false],
    ["as soon as approved", "2026-12-18T09:59:00Z", "Approve and publish now", true],
  ])("asks YouTube's questions before approving a video to publish %s", async (_, publish_at, button, now) => {
    const user = userEvent.setup();
    const options = { title: "Bread", privacy: "public", made_for_kids: null, synthetic_media: null, tags: [], notify_subscribers: true, format: "video" } as const;
    const post = scheduledPost({ status: "pending_approval", publish_at, targets: [target({ options } as never)] });
    const { calls } = renderPanel(post, true, {
      "POST /v1/w/:wid/scheduled-posts/:id/approve": () => json({ ...post, status: "scheduled" }),
    });

    expect(screen.getByRole("button", { name: button })).toBeDisabled();
    await user.click(within(screen.getByRole("group", { name: "Is this video made for kids?" })).getByLabelText("No"));
    expect(screen.getByRole("button", { name: button })).toBeDisabled();
    await user.click(within(screen.getByRole("group", { name: /realistic AI-made/ })).getByLabelText("Yes"));
    await user.click(screen.getByRole("button", { name: button }));

    await waitFor(() => {
      const call = calls.find((c) => c.path === "/v1/w/w1/scheduled-posts/sp1/approve");
      expect(call?.body).toEqual({ now, made_for_kids: false, synthetic_media: true });
    });
  });

  it("shows the author the note on a sent-back draft", () => {
    renderPanel(scheduledPost({ status: "draft", review_note: "Use the summer photo." }), false);

    expect(screen.getByText("Sent back for changes")).toBeInTheDocument();
    expect(screen.getByText("Use the summer photo.")).toBeInTheDocument();
  });
});
