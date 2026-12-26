import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { SocialAccount } from "@/lib/api/types";

import { AccountCard, type AccountActions } from "./AccountCard";

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => {};
  Element.prototype.scrollIntoView ??= () => {};
});

const base: SocialAccount = {
  id: "a1",
  platform: "instagram",
  display_name: "Maple Bakery",
  username: "maple.bakery",
  profile_picture_url: null,
  phone_number: null,
  status: "active",
  last_error: null,
  ai_mode: "suggest",
  ai_analysis_enabled: true,
  auto_hide_spam: false,
  connected_at: "2026-09-28T10:00:00Z",
  token_expires_at: "2026-11-27T10:00:00Z",
  capabilities: ["dm_send"],
  sandbox: false,
  deleting: false,
  last_synced_at: null,
};

const idle = { saving: false, reconnecting: false, retrying: false, disconnecting: false, deleting: false };

function actions(): AccountActions {
  return {
    onChange: vi.fn(),
    onReconnect: vi.fn(),
    onRetrySubscribe: vi.fn(),
    onDisconnect: vi.fn(),
    onDelete: vi.fn().mockResolvedValue(undefined),
  };
}

function renderCard(account: Partial<SocialAccount> = {}, props: { canManage?: boolean; plan?: "free" | "pro" } = {}) {
  const handlers = actions();
  render(
    <AccountCard
      account={{ ...base, ...account }}
      plan={props.plan ?? "free"}
      canManage={props.canManage ?? true}
      busy={idle}
      actions={handlers}
    />,
  );
  return { handlers, card: screen.getByRole("article", { name: "Maple Bakery" }) };
}

/** The switches sit behind the collapsed "AI settings" disclosure. */
async function openSettings(card: HTMLElement) {
  await userEvent.click(within(card).getByRole("button", { name: "AI settings" }));
}

const buttons = (card: HTMLElement) =>
  within(card).getAllByRole("button").map((b) => b.textContent || b.getAttribute("aria-label"));

describe("AccountCard (UX-SCR-07)", () => {
  it("shows the account, its status and its settings", async () => {
    const { card } = renderCard();
    expect(within(card).getByText("@maple.bakery")).toBeInTheDocument();
    expect(within(card).getByText("Connected")).toBeInTheDocument();
    expect(within(card).getByRole("combobox", { name: /AI replies/ })).toBeInTheDocument();
    await openSettings(card);
    expect(within(card).getByRole("switch", { name: /AI analysis/ })).toBeChecked();
    expect(within(card).getByRole("switch", { name: /Hide spam comments/ })).not.toBeChecked();
    expect(within(card).queryByRole("button", { name: "Reconnect" })).not.toBeInTheDocument();
  });

  it("sends a switch change as a patch", async () => {
    const { card, handlers } = renderCard();
    await openSettings(card);
    await userEvent.click(within(card).getByRole("switch", { name: /Hide spam comments/ }));
    expect(handlers.onChange).toHaveBeenCalledWith({ auto_hide_spam: true });
  });

  it("AI settings is a collapsed disclosure that shows and hides the switches", async () => {
    const { card } = renderCard();
    const toggle = within(card).getByRole("button", { name: "AI settings" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    const panel = document.getElementById(toggle.getAttribute("aria-controls")!);
    expect(panel).not.toBeNull();
    expect(card).toContainElement(panel);
    expect(within(card).queryByRole("switch")).toBeNull();
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(within(card).getAllByRole("switch")).toHaveLength(2);
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(within(card).queryByRole("switch")).toBeNull();
  });

  it("offers Reconnect with the reason when the token stopped working", async () => {
    const { card, handlers } = renderCard({
      status: "needs_reconnect",
      last_error: "Instagram stopped accepting this connection.",
    });
    expect(within(card).getByText("Needs reconnecting")).toBeInTheDocument();
    expect(within(card).getByRole("status")).toHaveTextContent("Instagram stopped accepting this connection.");
    await userEvent.click(within(card).getByRole("button", { name: "Reconnect" }));
    expect(handlers.onReconnect).toHaveBeenCalledOnce();
  });

  it("offers Retry when the webhook subscription failed", async () => {
    const { card, handlers } = renderCard({ status: "error", last_error: "Couldn't subscribe to messages. Try again." });
    expect(within(card).getByRole("status")).toHaveTextContent("Couldn't subscribe to messages. Try again.");
    await userEvent.click(within(card).getByRole("button", { name: "Retry" }));
    expect(handlers.onRetrySubscribe).toHaveBeenCalledOnce();
  });

  it("hides settings and Disconnect once disconnected", async () => {
    const { card } = renderCard({ status: "disconnected" });
    expect(within(card).getByText("Disconnected")).toBeInTheDocument();
    expect(within(card).queryByRole("switch")).not.toBeInTheDocument();
    expect(within(card).queryByRole("combobox", { name: /AI replies/ })).toBeNull();
    expect(within(card).queryByRole("button", { name: "AI settings" })).toBeNull();
    expect(within(card).getByRole("button", { name: "Reconnect" })).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: /More actions/ }));
    expect(await screen.findByRole("menuitem", { name: "Delete account and data" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Disconnect" })).toBeNull();
  });

  it("is read-only for agents", async () => {
    const { card } = renderCard({}, { canManage: false });
    expect(within(card).getByRole("combobox", { name: /AI replies/ })).toBeDisabled();
    await openSettings(card);
    expect(within(card).getByRole("switch", { name: /AI analysis/ })).toBeDisabled();
    expect(within(card).queryByRole("button", { name: /More actions/ })).not.toBeInTheDocument();
  });

  it("a YouTube channel has no AI controls and names its API", () => {
    const { card } = renderCard({ platform: "youtube", username: "maplebakery" });
    expect(within(card).getByRole("img", { name: "YouTube" })).toBeInTheDocument();
    expect(within(card).getByText("YouTube Data API")).toBeInTheDocument();
    expect(within(card).queryByText("AI replies")).toBeNull();
    expect(within(card).queryByText("AI analysis")).toBeNull();
    expect(within(card).queryByText("Hide spam comments")).toBeNull();
    expect(within(card).getByRole("button", { name: /More actions/ })).toBeInTheDocument(); // Disconnect is in this menu (C-197)
    expect(within(card).queryByRole("button", { name: "AI settings" })).toBeNull();
  });

  it("marks sandbox accounts", () => {
    const { card } = renderCard({ sandbox: true });
    expect(within(card).getByText("Sandbox")).toBeInTheDocument();
  });

  it("names the API it uses and when it last synced, when it has (C-066)", () => {
    const threeHoursAgo = new Date(Date.now() - 3 * 3_600_000 - 60_000).toISOString();
    const { card } = renderCard({ last_synced_at: threeHoursAgo });
    expect(within(card).getByText("Instagram API")).toBeInTheDocument();
    expect(within(card).getByText("synced 3h ago")).toHaveAttribute("title", expect.stringMatching(/^Last synced /));
    expect(within(card).getByRole("img", { name: "Instagram" })).toBeInTheDocument();
  });

  it("says nothing about syncing before the first sync; WhatsApp is the Cloud API", async () => {
    const { card } = renderCard({ platform: "whatsapp", last_synced_at: null });
    expect(within(card).getByText("WhatsApp Cloud API")).toBeInTheDocument();
    expect(within(card).queryByText(/synced/)).toBeNull();
    await openSettings(card);
    expect(within(card).getByRole("switch", { name: /AI analysis/ })).toBeInTheDocument();
    // No spam switch: WhatsApp has no comments.
    expect(within(card).queryByRole("switch", { name: /Hide spam comments/ })).toBeNull();
  });

  it("a disconnected card offers Reconnect and the menu; nothing on it says delete (D-09)", () => {
    const { card } = renderCard({ status: "disconnected" });
    expect(buttons(card)).toEqual(["Reconnect", "More actions for Maple Bakery"]);
  });

  it("a connected card shows no Reconnect and keeps Disconnect in the menu, no red (D-09)", async () => {
    const { card } = renderCard();
    expect(buttons(card)).toEqual(["AI settings", "More actions for Maple Bakery"]);
    expect(card.innerHTML).not.toMatch(/[\s"](?:text|bg)-danger/);
    await userEvent.click(within(card).getByRole("button", { name: /More actions/ }));
    const items = await screen.findAllByRole("menuitem");
    expect(items.map((item) => item.textContent?.trim())).toEqual(["Disconnect", "Delete account and data"]);
  });

  it("a connected sandbox gets the same menu", async () => {
    const { card } = renderCard({ sandbox: true });
    expect(buttons(card)).toEqual(["AI settings", "More actions for Maple Bakery"]);
    await userEvent.click(within(card).getByRole("button", { name: /More actions/ }));
    expect(await screen.findByRole("menuitem", { name: "Disconnect" })).toBeInTheDocument();
  });

  it("choosing Auto on Free reaches the handler (the page opens the upgrade dialog)", async () => {
    const { card, handlers } = renderCard({}, { plan: "free" });
    await userEvent.click(within(card).getByRole("combobox", { name: /AI replies/ }));
    await userEvent.click(await screen.findByRole("option", { name: /Auto/ }));
    expect(handlers.onChange).toHaveBeenCalledWith({ ai_mode: "auto" });
  });

  it("asks before disconnecting, and keeps the data (FR-CON-06)", async () => {
    const { card, handlers } = renderCard();
    await userEvent.click(within(card).getByRole("button", { name: /More actions/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Disconnect" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Disconnect @maple.bakery?")).toBeInTheDocument();
    expect(within(dialog).getByText(/stay here for reference/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("checkbox")).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Disconnect" }));
    expect(handlers.onDisconnect).toHaveBeenCalledOnce();
    expect(handlers.onDelete).not.toHaveBeenCalled();
  });
});

describe("deleting an account's data (C-067)", () => {
  async function open(card: HTMLElement) {
    const user = userEvent.setup();
    await user.click(within(card).getByRole("button", { name: /More actions/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete account and data" }));
    const dialog = await screen.findByRole("alertdialog");
    return { user, dialog, input: within(dialog).getByLabelText(/to confirm/) };
  }

  it("Delete account and data on a connected account says what goes and what stays, and needs the handle typed", async () => {
    const { card, handlers } = renderCard();
    const { user, dialog, input } = await open(card);
    expect(within(dialog).getByText("Disconnect @maple.bakery and delete its data?")).toBeInTheDocument();
    const deleted = within(dialog).getByRole("region", { name: "Deleted" });
    expect(within(deleted).getByText("Its conversations, messages and contacts")).toBeInTheDocument();
    const kept = within(dialog).getByRole("region", { name: "Kept" });
    expect(within(kept).getByText("Your knowledge base and AI settings")).toBeInTheDocument();
    expect(within(kept).getByText("Workspace settings, members and billing")).toBeInTheDocument();

    const confirm = within(dialog).getByRole("button", { name: "Disconnect and delete" });
    expect(confirm).toBeDisabled();
    await user.type(input, "maple");
    expect(confirm).toBeDisabled();
    await user.clear(input);
    await user.type(input, "MAPLE.bakery");
    expect(confirm).toBeEnabled();
    await user.click(confirm);
    expect(handlers.onDelete).toHaveBeenCalledWith("MAPLE.bakery", "disconnect");
    await vi.waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("a disconnected account uses the same dialog, in its Remove wording; a WhatsApp number can be typed with any spacing", async () => {
    const { card, handlers } = renderCard({
      status: "disconnected",
      platform: "whatsapp",
      username: null,
      phone_number: "+91 98765 43210",
    });
    const { user, dialog, input } = await open(card);
    expect(within(dialog).getByText("Remove Maple Bakery?")).toBeInTheDocument();
    expect(within(dialog).getByText("+91 98765 43210")).toBeInTheDocument();
    await user.type(input, "919876543210");
    await user.click(within(dialog).getByRole("button", { name: "Remove account" }));
    expect(handlers.onDelete).toHaveBeenCalledWith("919876543210", "remove");
  });

  it("shows the API's refusal of the typed handle under the field and stays open", async () => {
    const { card, handlers } = renderCard();
    vi.mocked(handlers.onDelete).mockRejectedValueOnce(
      new ApiError({
        type: "https://api.amplychat.com/errors/validation_error",
        title: "The request is not valid",
        status: 422,
        code: "validation_error",
        errors: [{ field: "confirm", message: "Type @maple.bakery exactly as shown to confirm." }],
      }),
    );
    const { user, dialog, input } = await open(card);
    await user.type(input, "@maple.bakery");
    await user.click(within(dialog).getByRole("button", { name: "Disconnect and delete" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Type @maple.bakery exactly as shown to confirm.");
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });

  it("a deleting account says so and offers nothing", () => {
    const { card } = renderCard({ status: "disconnected", deleting: true });
    expect(card).toHaveAttribute("data-status", "deleting");
    expect(within(card).getByText("Deleting…")).toBeInTheDocument();
    expect(within(card).getByRole("status")).toHaveTextContent("It disappears from this list when done.");
    expect(within(card).queryAllByRole("button")).toEqual([]);
    expect(within(card).queryByRole("switch")).toBeNull();
  });

  it("a delete still waiting shows its date and Reconnect keeps the data (C-214)", async () => {
    const due = new Date(Date.now() + 10 * 86_400_000).toISOString();
    const { card, handlers } = renderCard({ status: "disconnected", deleting: true, deletion_due_at: due });
    expect(within(card).getByText(/^Deletes on /)).toBeInTheDocument();
    expect(within(card).getByRole("status")).toHaveTextContent("Reconnect before then to keep it.");
    expect(buttons(card)).toEqual(["Reconnect"]);
    await userEvent.click(within(card).getByRole("button", { name: "Reconnect" }));
    expect(handlers.onReconnect).toHaveBeenCalled();
  });

  it("a waiting delete offers no Reconnect to an agent, nor once its day has passed", () => {
    const due = new Date(Date.now() + 10 * 86_400_000).toISOString();
    const viewer = renderCard({ status: "disconnected", deleting: true, deletion_due_at: due }, { canManage: false });
    expect(within(viewer.card).queryAllByRole("button")).toEqual([]);
    cleanup();
    const past = new Date(Date.now() - 60_000).toISOString();
    const { card } = renderCard({ status: "disconnected", deleting: true, deletion_due_at: past });
    expect(within(card).getByText("Deleting…")).toBeInTheDocument();
    expect(within(card).queryAllByRole("button")).toEqual([]);
  });

  it("a YouTube account without analytics access hints at reconnecting", async () => {
    const { handlers, card } = renderCard({ platform: "youtube", display_name: "Maple Bakery", capabilities: ["comments"] });
    const hint = within(card).getByTestId("reconnect-insights");
    expect(hint).toHaveTextContent("Reconnect to add watch time and subscriber changes");
    await userEvent.click(within(hint).getByRole("button", { name: "Reconnect" }));
    expect(handlers.onReconnect).toHaveBeenCalled();
  });

  it("no hint once analytics access is granted", () => {
    const { card } = renderCard({ platform: "youtube", capabilities: ["comments", "account_insights"] });
    expect(within(card).queryByTestId("reconnect-insights")).not.toBeInTheDocument();
  });

  it("a Telegram account has AI replies but no comments, and says when it can't answer (C-239)", async () => {
    const { card } = renderCard({ platform: "telegram", username: "maplebakery", capabilities: ["read_receipts"] });
    expect(within(card).getByRole("combobox", { name: /AI replies/ })).toBeInTheDocument();
    await openSettings(card);
    expect(within(card).queryByText("Hide spam comments")).toBeNull();
    expect(within(card).getByTestId("telegram-no-reply")).toBeInTheDocument();
    cleanup();
    const ok = renderCard({ platform: "telegram", capabilities: ["dm_send"] });
    expect(within(ok.card).queryByTestId("telegram-no-reply")).toBeNull();
  });
});
