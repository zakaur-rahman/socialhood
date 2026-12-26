import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { handOff, resetAgentHandoff, useAgentHandoff } from "@/lib/agent/handoff";
import { keys, type ConversationFilters } from "@/lib/api/queries/keys";
import type { Conversation, Message, Order, SendMessage } from "@/lib/api/types";
import { resetInboxStore, useInboxStore } from "@/lib/inbox/store";
import { toZonedInputs } from "@/lib/tz";
import { dayLabel } from "@/lib/day";
import { scheduleCard } from "@/test/agent";
import { account, conversation, json, listItem, message, noContent, problem, renderWithApi, suggestion, type Call } from "@/test/api";

import { ThreadView } from "./ThreadView";

const nav = vi.hoisted(() => ({ search: "", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/w/maple/inbox/c1",
  useRouter: () => ({ replace: nav.replace, push: () => undefined }),
  useSearchParams: () => new URLSearchParams(nav.search),
}));

const priya = conversation({ id: "c1" });
const kabir = conversation({
  id: "c2",
  contact: {
    id: "p2",
    display_name: "Kabir Shah",
    username: "kabir",
    profile_picture_url: null,
    first_seen_at: "2026-09-20T09:00:00Z",
    platform_user_id: "178",
    name_source: "platform",
    auto_replies_off: false,
  },
});

const threads: Record<string, Message[]> = {
  c1: [message({ id: "m1", conversation_id: "c1", text: "Do you ship to Dubai?", occurred_at: "2026-09-28T11:55:00Z" })],
  c2: [message({ id: "m2", conversation_id: "c2", text: "Is COD available?", occurred_at: "2026-09-28T10:00:00Z" })],
};

type SendHandler = (call: Call) => Response | Promise<Response>;

function handlers(onSend: SendHandler, conversations: Record<string, Conversation> = { c1: priya, c2: kabir }) {
  return {
    "GET /v1/w/:wid/social-accounts": () => json({ items: [account()] }),
    "GET /v1/w/:wid/conversations/:id": (_: Call, p: Record<string, string>) => json(conversations[p.id]),
    "GET /v1/w/:wid/conversations/:id/messages": (_: Call, p: Record<string, string>) =>
      json({ items: threads[p.id] ?? [], next_cursor: null }),
    "POST /v1/w/:wid/conversations/:id/messages": onSend,
    "POST /v1/w/:wid/conversations/:id/read": () => noContent(),
  };
}

function stored(call: Call, status: Message["status"] = "queued"): Message {
  const body = call.body as SendMessage;
  return message({
    id: "m-server",
    conversation_id: "c1",
    client_id: body.client_id,
    direction: "outbound",
    source: "human",
    text: body.text ?? null,
    status,
    occurred_at: "2026-09-28T12:00:00Z",
  });
}

async function replyWith(text: string) {
  const user = userEvent.setup();
  const box = await screen.findByRole("textbox", { name: /Reply to/ });
  await user.type(box, `${text}{Enter}`);
  return user;
}

beforeEach(() => {
  resetInboxStore();
  resetAgentHandoff();
  nav.search = "";
  nav.replace.mockClear();
});

describe("ThreadView: optimistic send (TR-FE-05)", () => {
  it("posts with client_id as the Idempotency-Key; a network drop fails with Retry, which reuses the key", async () => {
    let attempts = 0;
    const { calls } = renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: handlers((call) => {
        attempts += 1;
        if (attempts === 1) throw new TypeError("Failed to fetch");
        return json(stored(call), 202);
      }),
    });
    await screen.findByText("Do you ship to Dubai?");
    await replyWith("Yes, 5–7 days");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("You're offline. Reconnect to send messages.");
    await userEvent.click(within(alert).getByRole("button", { name: "Retry" }));

    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    const sends = calls.filter((c) => c.method === "POST" && c.path.endsWith("/messages"));
    expect(sends).toHaveLength(2);
    const [first, second] = sends;
    const key = first.headers.get("Idempotency-Key");
    expect(key).toMatch(/^[0-9a-f-]{36}$/);
    expect(second.headers.get("Idempotency-Key")).toBe(key);
    expect(first.body).toEqual(second.body);
    expect((first.body as SendMessage).client_id).toBe(key);
    expect(screen.getAllByText("Yes, 5–7 days")).toHaveLength(1);
  });

  it("shows the mapped reason when the API refuses", async () => {
    renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: handlers(() => problem(409, "reply_window_closed", "The reply window is closed.")),
    });
    await screen.findByText("Do you ship to Dubai?");
    await replyWith("Hello?");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Instagram allows replies for 24 hours after the customer's last message.");
    expect(within(alert).queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
    await userEvent.click(within(alert).getByRole("button", { name: "Discard" }));
    expect(screen.queryByText("Hello?")).not.toBeInTheDocument();
  });

  it("shows the field's reason when the API finds the request invalid", async () => {
    const invalid = () =>
      new Response(
        JSON.stringify({
          type: "about:blank",
          title: "validation_error",
          status: 422,
          code: "validation_error",
          errors: [{ field: "text", message: "Instagram messages can be up to 1,000 bytes; this one is 1,200." }],
        }),
        { status: 422, headers: { "Content-Type": "application/problem+json" } },
      );
    renderWithApi(<ThreadView key="c1" conversationId="c1" />, { handlers: handlers(invalid) });
    await screen.findByText("Do you ship to Dubai?");
    await replyWith("Hello?");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Instagram messages can be up to 1,000 bytes; this one is 1,200.",
    );
  });

  it("shows the queued bubble at once, then the server's copy", async () => {
    let release: () => void = () => {};
    renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: handlers(
        (call) =>
          new Promise<Response>((resolve) => {
            release = () => resolve(json(stored(call, "sent"), 202));
          }),
      ),
    });
    await screen.findByText("Do you ship to Dubai?");
    await replyWith("On its way");
    expect(await screen.findByRole("img", { name: "Queued" })).toBeInTheDocument();
    release();
    expect(await screen.findByRole("img", { name: "Sent" })).toBeInTheDocument();
    expect(screen.getAllByText("On its way")).toHaveLength(1);
  });
});

describe("ThreadView: state isolation (TR-FE-06, FR-INB-02)", () => {
  it("switching conversations shows none of the previous one's drafts or failed messages", async () => {
    const user = userEvent.setup();
    const view = renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: handlers(() => problem(503, "platform_unavailable", "Instagram didn't respond.")),
    });
    await screen.findByText("Do you ship to Dubai?");
    await replyWith("This one fails");
    await screen.findByRole("alert");
    await user.type(screen.getByRole("textbox", { name: /Reply to/ }), "A draft for Priya");

    view.rerender(<ThreadView key="c2" conversationId="c2" />);
    await screen.findByText("Is COD available?");
    expect(screen.getByRole("textbox", { name: "Reply to Kabir Shah" })).toHaveValue("");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText("This one fails")).not.toBeInTheDocument();
    expect(screen.queryByText("Do you ship to Dubai?")).not.toBeInTheDocument();

    // Back in Priya's conversation, her draft and her failed reply are still hers.
    view.rerender(<ThreadView key="c1" conversationId="c1" />);
    expect(await screen.findByRole("textbox", { name: "Reply to Priya Nair" })).toHaveValue("A draft for Priya");
    expect(screen.getByText("This one fails")).toBeInTheDocument();
  });
});

describe("ThreadView: read state (FR-INB-04)", () => {
  it("marks the conversation read when it opens, in every cached list", async () => {
    const filters: ConversationFilters = { view: "all", platform: null, accountId: null, q: "" };
    const unread = conversation({ id: "c1", unread_count: 2 });
    const { calls, queryClient } = renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: handlers(() => noContent(), { c1: unread }),
    });
    queryClient.setQueryData(keys.conversations("w1", filters), {
      pages: [{ items: [listItem({ id: "c1", unread_count: 2 })], next_cursor: null }],
      pageParams: [null],
    });
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/v1/w/w1/conversations/c1/read")).toBe(true));
    const list = queryClient.getQueryData<{ pages: { items: { unread_count: number }[] }[] }>(keys.conversations("w1", filters));
    expect(list?.pages[0].items[0].unread_count).toBe(0);
  });
});

describe("ThreadView: follow-up reminder link (F-18)", () => {
  it("opens the scheduler for ?schedule=1 and removes the parameter", async () => {
    nav.search = "schedule=1";
    renderWithApi(<ThreadView key="c1" conversationId="c1" />, { handlers: handlers(() => noContent()) });
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await waitFor(() => expect(nav.replace).toHaveBeenCalledWith("/w/maple/inbox/c1", { scroll: false }));
  });

  it("FR-AGT-03: an Ask Amplychat card opens the scheduler with its message and time, once", async () => {
    // Times relative to now, inside an open reply window.
    const hour = 60 * 60_000;
    const sendAt = new Date(Math.ceil((Date.now() + 3 * hour) / 60_000) * 60_000).toISOString();
    const closesAt = new Date(Date.now() + 10 * hour).toISOString();
    const open = conversation({ id: "c1", reply_window: { state: "open", closes_at: closesAt } });
    handOff(
      scheduleCard({
        prefill: { conversation_id: "c1", text: "Your order ships Monday.", send_at: sendAt, window_closes_at: closesAt },
      }),
    );
    renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: handlers(() => noContent(), { c1: open, c2: kabir }),
    });
    const popover = await screen.findByRole("dialog");
    expect(within(popover).getByText(/Prepared by Ask Amplychat/)).toBeInTheDocument();
    const expected = toZonedInputs(new Date(sendAt), "Asia/Kolkata");
    expect(within(popover).getByLabelText("Date")).toHaveTextContent(dayLabel(expected.date) ?? "");
    expect(within(popover).getByLabelText("Time")).toHaveValue(expected.time);
    expect(screen.getByRole("textbox", { name: /Reply to/ })).toHaveValue("Your order ships Monday.");
    // Taken: it doesn't open again for the same hand-off.
    expect(useAgentHandoff.getState().schedule.c1).toBeUndefined();
  });

  // UI-051: Open never overwrites a reply the member typed without asking.
  it("an Ask Amplychat card keeps a typed reply until the member says to replace it", async () => {
    const user = userEvent.setup();
    const hour = 60 * 60_000;
    const closesAt = new Date(Date.now() + 10 * hour).toISOString();
    const open = conversation({ id: "c1", reply_window: { state: "open", closes_at: closesAt } });
    useInboxStore.getState().setDraft("c1", "My own words");
    handOff(
      scheduleCard({
        prefill: { conversation_id: "c1", text: "Your order ships Monday.", send_at: null, window_closes_at: closesAt },
      }),
    );
    renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: handlers(() => noContent(), { c1: open, c2: kabir }),
    });
    const ask = await screen.findByRole("alertdialog", { name: "Replace your reply?" });
    expect(within(ask).getByTestId("replace-ask-text")).toHaveTextContent("Your order ships Monday.");
    expect(screen.getByRole("textbox", { name: /Reply to/, hidden: true })).toHaveValue("My own words");
    await user.click(within(ask).getByRole("button", { name: "Keep my reply" }));
    expect(screen.getByRole("textbox", { name: /Reply to/ })).toHaveValue("My own words");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("keeps the scheduler closed without it", async () => {
    renderWithApi(<ThreadView key="c1" conversationId="c1" />, { handlers: handlers(() => noContent()) });
    expect(await screen.findByRole("button", { name: "Schedule message" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(nav.replace).not.toHaveBeenCalled();
  });
});

describe("ThreadView: reply and react (GR-42)", () => {
  it("Reply puts the message in the composer and the send quotes it", async () => {
    const { calls } = renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: handlers((call) => json(stored(call), 202)),
    });
    await screen.findByText("Do you ship to Dubai?");
    await userEvent.click(screen.getByRole("button", { name: "Reply" }));
    expect(screen.getByTestId("replying-to")).toHaveTextContent("Do you ship to Dubai?");
    await replyWith("Yes, 5–7 days");

    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/messages"))).toBe(true));
    const send = calls.find((c) => c.method === "POST" && c.path.endsWith("/messages"))!;
    expect((send.body as SendMessage).reply_to_message_id).toBe("m1");
    expect(screen.queryByTestId("replying-to")).not.toBeInTheDocument();
  });

  it("an Instagram heart is sent at once and rolled back when refused", async () => {
    const { calls } = renderWithApi(<ThreadView key="c1" conversationId="c1" />, {
      handlers: {
        ...handlers((call) => json(stored(call), 202)),
        "PUT /v1/w/:wid/conversations/:id/messages/:mid/reaction": () =>
          problem(409, "reaction_not_supported", "Only a heart can be sent here"),
      },
    });
    await screen.findByText("Do you ship to Dubai?");
    await userEvent.click(screen.getByRole("button", { name: "React with ❤️" }));

    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.path).toContain("/conversations/c1/messages/m1/reaction");
    expect(put.body).toEqual({ emoji: "❤️" });
    await waitFor(() => expect(screen.queryByRole("img", { name: /Reactions:/ })).not.toBeInTheDocument());
  });
});

describe("ThreadView: change a sent Telegram message (C-240)", () => {
  const reply = message({
    id: "t2",
    conversation_id: "c5",
    direction: "outbound",
    source: "human",
    status: "sent",
    text: "Until 6",
    occurred_at: "2026-09-28T11:56:00Z",
  });
  const inTelegram = message({ ...reply, id: "t3", source: "native_app", text: "Typed in Telegram" });

  function open(capabilities: string[], extra: Record<string, (call: Call) => Response> = {}) {
    threads.c5 = [inTelegram, reply, message({ id: "t1", conversation_id: "c5", text: "Is it open?", occurred_at: "2026-09-28T11:55:00Z" })];
    const chat = conversation({ id: "c5", platform: "telegram" });
    const telegram = { ...account(), id: chat.social_account_id, platform: "telegram", capabilities } as ReturnType<typeof account>;
    return renderWithApi(<ThreadView key="c5" conversationId="c5" />, {
      handlers: {
        ...handlers(() => noContent(), { c5: chat }),
        "GET /v1/w/:wid/social-accounts": () => json({ items: [telegram] }),
        ...extra,
      },
    });
  }

  it("Edit saves the new text, and only our own Amplychat message offers it", async () => {
    const { calls } = open(["dm_send", "edit_sent", "unsend"], {
      "PATCH /v1/w/:wid/conversations/:id/messages/:mid": () =>
        json({ ...reply, text: "Until 7", edited_at: "2026-09-28T11:58:00Z" }),
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = screen.getByRole("dialog", { name: "Edit message" });
    const box = within(dialog).getByRole("textbox", { name: "Message" });
    expect(box).toHaveValue("Until 6");
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(box);
    await user.type(box, "Until 7");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const patch = calls.find((c) => c.method === "PATCH")!;
    expect(patch.path).toContain("/conversations/c5/messages/t2");
    expect(patch.body).toEqual({ text: "Until 7" });
    expect(await screen.findByText("Until 7")).toBeInTheDocument();
  });

  it("Unsend asks first; a refusal keeps the message and the question", async () => {
    let refuse = true;
    const { calls } = open(["dm_send", "edit_sent", "unsend"], {
      "DELETE /v1/w/:wid/conversations/:id/messages/:mid": () =>
        refuse ? problem(502, "platform_unavailable", "Telegram didn't respond") : json({ ...reply, text: null, deleted_at: "2026-09-28T11:58:00Z" }),
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Unsend" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    const ask = screen.getByRole("alertdialog", { name: "Unsend this message?" });
    await user.click(within(ask).getByRole("button", { name: "Unsend" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1));
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    refuse = false;
    await user.click(await within(ask).findByRole("button", { name: "Unsend" }));
    expect(await screen.findByText("Message unsent")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("offers only what the account's permissions allow", async () => {
    open(["dm_send", "edit_sent"]);
    expect(await screen.findByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unsend" })).not.toBeInTheDocument();
  });
});

describe("ThreadView: a WhatsApp cart (C-218)", () => {
  it("shows the order card in the bubble and the order's reply in the AI draft's place", async () => {
    const cart = message({ id: "m9", conversation_id: "c9", text: "Order #1: 1 x Handloom Saree", order: { id: "o1", number: 1 } });
    threads.c9 = [cart];
    const order = {
      id: "o1",
      number: 1,
      status: "awaiting_payment",
      currency: "INR",
      total_minor: 249900,
      address: null,
      items: [{ id: "l1", name: "Handloom Saree", variant_title: null, quantity: 1, line_total_minor: 249900 }],
    } as Order;
    renderWithApi(<ThreadView key="c9" conversationId="c9" />, {
      handlers: {
        ...handlers(() => noContent(), {
          c9: conversation({ id: "c9", platform: "whatsapp", pending_suggestion: suggestion({ conversation_id: "c9", message_id: "m9" }) }),
        }),
        "GET /v1/w/:wid/orders/:id": () => json(order),
        "GET /v1/w/:wid/orders": () => json({ items: [], total: 0, limits: { entitled: true, razorpay_ready: true, upi_ready: false } }),
      },
    });
    expect(await screen.findByTestId("order-card")).toHaveTextContent("Order #1");
    expect(await screen.findByTestId("order-reply-text")).toHaveTextContent("Thanks for your order! Order #1");
    expect(screen.getByRole("button", { name: "Send with payment link" })).toBeInTheDocument();
    expect(screen.queryByText("AI draft:")).not.toBeInTheDocument();
  });
});
