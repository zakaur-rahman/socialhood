import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { account, json, noContent, problem, renderWithApi, workspace, type Call } from "@/test/api";

import ConnectionsPage from "./page";

const toast = vi.hoisted(() => Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const nav = vi.hoisted(() => ({ search: "", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.search),
  usePathname: () => "/w/maple/connections",
  useRouter: () => ({ push: vi.fn(), replace: nav.replace }),
}));

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => {};
  Element.prototype.scrollIntoView ??= () => {};
});

beforeEach(() => {
  nav.search = "";
  nav.replace.mockReset();
  toast.success.mockReset();
  toast.error.mockReset();
});

function renderPage(complete: (call: Call) => Response) {
  return renderWithApi(<ConnectionsPage />, {
    handlers: {
      "GET /v1/w/:wid/social-accounts": () => json({ items: [] }),
      "POST /v1/w/:wid/social-accounts/instagram/complete": complete,
    },
  });
}

const completeCalls = (calls: Call[]) => calls.filter((c) => c.path.endsWith("/instagram/complete"));

describe("finishing an Instagram connect (F-03, X-1)", () => {
  it("posts the nonce once, drops it from the URL and names the account", async () => {
    nav.search = "instagram=n0nce";
    const { calls, rerender } = renderPage(() => json(account({ username: "maple.bakery" })));

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Instagram connected: @maple.bakery"));
    rerender(<ConnectionsPage />);
    expect(completeCalls(calls).map((c) => c.body)).toEqual([{ nonce: "n0nce" }]);
    expect(calls.find((c) => c.path.endsWith("/instagram/complete"))?.path).toBe(
      "/v1/w/w1/social-accounts/instagram/complete",
    );
    expect(nav.replace).toHaveBeenCalledWith("/w/maple/connections", { scroll: false });
  });

  it.each([
    [problem(404, "not_found", "gone"), "That connection link expired."],
    [
      problem(403, "forbidden", "not yours"),
      "This Instagram connection was started by someone else, so it wasn't added. To connect your own account, use Connect Instagram.",
    ],
    [
      problem(409, "account_in_use", "in use"),
      "This account is connected to another Amplychat workspace. Disconnect it there first.",
    ],
  ])("explains a refused nonce", async (response, message) => {
    nav.search = "instagram=n0nce";
    renderPage(() => response);
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(toast.error).not.toHaveBeenCalled();
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("still shows the callback's own errors without calling the API", async () => {
    nav.search = "error=access_denied";
    const { calls } = renderPage(() => json(account()));
    expect(await screen.findByText("Connection cancelled")).toBeInTheDocument();
    expect(completeCalls(calls)).toEqual([]);
  });

  it("keeps the last connect error inline with Try again until dismissed (UI-061)", async () => {
    const user = userEvent.setup();
    nav.search = "error=connect_failed";
    renderPage(() => json(account()));
    expect(await screen.findByText("Instagram didn't respond. Try again.")).toBeInTheDocument();
    expect(toast.error).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Instagram didn't respond. Try again.")).toBeNull();
  });

  it("an error that can't be retried has no Try again", async () => {
    nav.search = "error=account_in_use";
    renderPage(() => json(account()));
    await screen.findByText(/connected to another Amplychat workspace/);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("the empty state offers every Connect button, once", async () => {
    renderPage(() => json(account()));
    expect(await screen.findByRole("button", { name: /Connect Instagram/ })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Connect Instagram/ })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /Connect Facebook/ })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /Connect WhatsApp/ })).toHaveLength(1);
    // Neither feature is on in this workspace.
    expect(screen.queryByRole("button", { name: /Connect (Telegram|YouTube)/ })).toBeNull();
  });

  it("the empty state offers Telegram and YouTube when the workspace has them", async () => {
    const user = userEvent.setup();
    const { calls } = renderWithApi(<ConnectionsPage />, {
      ws: { ...workspace, features: ["telegram", "youtube"] },
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items: [] }),
        "POST /v1/w/:wid/social-accounts/telegram/connect": () => json({}, 500),
        "POST /v1/w/:wid/social-accounts/youtube/connect": () => json({}, 500),
      },
    });
    await user.click(await screen.findByRole("button", { name: "Connect Telegram" }));
    await user.click(screen.getByRole("button", { name: "Connect YouTube" }));
    await waitFor(() =>
      expect(calls.map((c) => c.path).filter((path) => path.endsWith("/connect"))).toEqual([
        "/v1/w/w1/social-accounts/telegram/connect",
        "/v1/w/w1/social-accounts/youtube/connect",
      ]),
    );
  });
});

describe("search and filters (C-066)", () => {
  const items = [
    account({ id: "a1", username: "maple.bakery", display_name: "Maple Bakery" }),
    account({
      id: "a2",
      platform: "whatsapp",
      username: null,
      display_name: "Maple Orders",
      phone_number: "+91 98765 43210",
    }),
    account({ id: "a3", username: "old.maple", display_name: "Old Maple", status: "disconnected" }),
    account({ id: "a4", username: "sandbox.shop", display_name: "Sandbox shop", sandbox: true }),
    account({
      id: "a5",
      username: "sandbox.gone",
      display_name: "Sandbox gone",
      sandbox: true,
      status: "disconnected",
    }),
  ];

  function renderList() {
    renderWithApi(<ConnectionsPage />, {
      handlers: { "GET /v1/w/:wid/social-accounts": () => json({ items }) },
    });
  }
  const cards = () => screen.getAllByRole("article").map((card) => card.getAttribute("aria-label"));
  const counts = (group: HTMLElement) => within(group).getAllByRole("radio").map((radio) => radio.textContent);

  it("counts every filter from the list and shows each one's accounts", async () => {
    const user = userEvent.setup();
    renderList();
    const filters = await screen.findByRole("radiogroup", { name: "Show accounts" });
    expect(counts(filters)).toEqual(["All6", "Connected3", "Disconnected2", "Sandboxes2"]);
    expect(within(filters).getByRole("radio", { name: /^All/ })).toHaveAttribute("aria-checked", "true");
    expect(cards()).toHaveLength(6);

    await user.click(within(filters).getByRole("radio", { name: /^Connected/ }));
    expect(cards()).toEqual(["Maple Bakery", "Maple Orders", "Sandbox shop"]);
    await user.click(within(filters).getByRole("radio", { name: /^Disconnected/ }));
    expect(cards()).toEqual(["Old Maple", "Sandbox gone"]);
    await user.click(within(filters).getByRole("radio", { name: /^Sandboxes/ }));
    expect(cards()).toEqual(["Sandbox shop", "Sandbox gone"]);
  });

  it("search matches names, handles and numbers, and the counts follow it", async () => {
    const user = userEvent.setup();
    renderList();
    const filters = await screen.findByRole("radiogroup", { name: "Show accounts" });
    const search = screen.getByRole("searchbox", { name: "Search accounts" });

    await user.type(search, "MAPLE");
    expect(cards()).toEqual(["Maple Bakery", "Maple Orders", "Old Maple"]);
    expect(counts(filters)).toEqual(["All3", "Connected2", "Disconnected1", "Sandboxes0"]);

    await user.clear(search);
    await user.type(search, "98765");
    expect(cards()).toEqual(["Maple Orders"]);

    await user.clear(search);
    await user.type(search, "@sandbox");
    await user.click(within(filters).getByRole("radio", { name: /^Disconnected/ }));
    expect(cards()).toEqual(["Sandbox gone"]);
  });

  it("nothing matching says so and can show everything again", async () => {
    const user = userEvent.setup();
    renderList();
    await screen.findByRole("radiogroup", { name: "Show accounts" });
    await user.type(screen.getByRole("searchbox", { name: "Search accounts" }), "zzz");
    expect(screen.getByText("No accounts match")).toBeInTheDocument();
    expect(screen.queryAllByRole("article")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Show all accounts" }));
    expect(cards()).toHaveLength(6);
    expect(screen.getByRole("searchbox", { name: "Search accounts" })).toHaveValue("");
  });

  it("lists an account being deleted as Deleting…, among the disconnected ones", async () => {
    renderWithApi(<ConnectionsPage />, {
      handlers: {
        "GET /v1/w/:wid/social-accounts": () =>
          json({ items: [account({ id: "a9", display_name: "Gone Soon", status: "disconnected", deleting: true })] }),
      },
    });
    const card = await screen.findByRole("article", { name: "Gone Soon" });
    expect(within(card).getByText("Deleting…")).toBeInTheDocument();
    expect(within(card).queryAllByRole("button")).toEqual([]);
    // One account: no chips or search to filter it with.
    expect(screen.queryByRole("radiogroup", { name: "Show accounts" })).toBeNull();
    expect(screen.queryByRole("searchbox", { name: "Search accounts" })).toBeNull();
  });

  it("one Add account menu lists Instagram, Facebook and WhatsApp", async () => {
    const user = userEvent.setup();
    renderList();
    await screen.findByRole("radiogroup", { name: "Show accounts" });
    expect(screen.queryByRole("button", { name: /Connect Instagram/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: /Add account/ }));
    expect(await screen.findByRole("menuitem", { name: /Instagram/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /Facebook/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /WhatsApp/ })).toBeInTheDocument();
  });

  it("Auto on the Free plan opens the upgrade dialog, with no request (UI-061)", async () => {
    const user = userEvent.setup();
    const { calls } = renderWithApi(<ConnectionsPage />, {
      ws: { ...workspace, plan: "free" },
      upgradeDialog: true,
      handlers: { "GET /v1/w/:wid/social-accounts": () => json({ items }) },
    });
    const card = await screen.findByRole("article", { name: "Maple Bakery" });
    await user.click(within(card).getByRole("combobox", { name: /AI replies/ }));
    await user.click(await screen.findByRole("option", { name: /Auto/ }));
    expect(await screen.findByTestId("upgrade-dialog")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "PATCH")).toEqual([]);
  });

  it("has no breadcrumb (D-08) and keeps the connect actions", async () => {
    renderList();
    expect(await screen.findByRole("heading", { level: 1, name: "Connections" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Breadcrumb" })).toBeNull();
    expect(screen.getByRole("button", { name: /Add account/ })).toBeInTheDocument();
  });
});

describe("deleting an account's data (C-067)", () => {
  it("Delete account and data sends the typed handle, then the list shows the day it goes (C-214)", async () => {
    const user = userEvent.setup();
    let deleting = false;
    const due = new Date(Date.now() + 15 * 86_400_000).toISOString();
    const { calls } = renderWithApi(<ConnectionsPage />, {
      handlers: {
        "GET /v1/w/:wid/social-accounts": () =>
          json({
            items: [account(deleting ? { status: "disconnected", deleting: true, deletion_due_at: due } : {})],
          }),
        "DELETE /v1/w/:wid/social-accounts/:account_id": () => {
          deleting = true;
          return noContent();
        },
      },
    });
    const card = await screen.findByRole("article", { name: "Maple Bakery" });
    await user.click(within(card).getByRole("button", { name: /More actions/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete account and data" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.type(within(dialog).getByLabelText(/to confirm/), "@maple.bakery");
    await user.click(within(dialog).getByRole("button", { name: "Disconnect and delete" }));

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("@maple.bakery disconnected. Its data is deleted after 15 days."),
    );
    const sent = calls.find((c) => c.method === "DELETE");
    expect(sent?.path).toBe("/v1/w/w1/social-accounts/a1");
    expect(Object.fromEntries(sent?.url.searchParams ?? [])).toEqual({
      delete_data: "true",
      confirm: "@maple.bakery",
    });
    expect(await within(card).findByText(/^Deletes on /)).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Reconnect" })).toBeInTheDocument();
  });

  it("a refusal other than the typed handle is a toast", async () => {
    const user = userEvent.setup();
    renderWithApi(<ConnectionsPage />, {
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items: [account({ status: "disconnected" })] }),
        "DELETE /v1/w/:wid/social-accounts/:account_id": () =>
          problem(409, "conflict", "Disconnect this account first, or use Disconnect and delete data."),
      },
    });
    const card = await screen.findByRole("article", { name: "Maple Bakery" });
    await user.click(within(card).getByRole("button", { name: /More actions/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete account and data" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.type(within(dialog).getByLabelText(/to confirm/), "maple.bakery");
    await user.click(within(dialog).getByRole("button", { name: "Remove account" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });
});

describe("connecting Facebook Pages (GR-29)", () => {
  const pages = [
    { id: "p1", name: "Maple Bakery", username: "maplebakery", picture_url: null, connected: false, can_connect: true, problem: null },
    { id: "p2", name: "Maple Cafe", username: null, picture_url: null, connected: false, can_connect: true, problem: null },
  ];

  it("Add account → Facebook asks the API to start, and a refusal is a toast", async () => {
    const user = userEvent.setup();
    const { calls } = renderWithApi(<ConnectionsPage />, {
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items: [account({ platform: "facebook", username: "maplebakery" })] }),
        "POST /v1/w/:wid/social-accounts/facebook/connect": () =>
          problem(503, "service_unavailable", "Facebook connections are not configured."),
      },
    });
    await user.click(await screen.findByRole("button", { name: /Add account/ }));
    await user.click(await screen.findByRole("menuitem", { name: /Facebook/ }));
    await waitFor(() => expect(calls.some((c) => c.path === "/v1/w/w1/social-accounts/facebook/connect")).toBe(true));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("opens the Pages dialog with the nonce Facebook sent back, and drops it from the address", async () => {
    nav.search = "facebook=n0nce";
    const { calls } = renderWithApi(<ConnectionsPage />, {
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items: [] }),
        "POST /v1/w/:wid/social-accounts/facebook/pages": () => json({ items: pages }),
      },
    });
    expect(await screen.findByRole("list", { name: "Your Facebook Pages" })).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/facebook/pages"))?.body).toEqual({ nonce: "n0nce" });
    expect(nav.replace).toHaveBeenCalledWith("/w/maple/connections", { scroll: false });
  });

  it("a cancelled Facebook login is explained, and nothing starts on its own", async () => {
    nav.search = "error=access_denied&platform=facebook";
    const { calls } = renderWithApi(<ConnectionsPage />, {
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items: [] }),
      },
    });
    expect(await screen.findByText("Connection cancelled")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(calls.filter((c) => c.path.endsWith("/connect"))).toEqual([]);
  });

  it("a Page's card names Facebook and its API", async () => {
    renderWithApi(<ConnectionsPage />, {
      handlers: {
        "GET /v1/w/:wid/social-accounts": () =>
          json({ items: [account({ platform: "facebook", username: "maplebakery", display_name: "Maple Bakery" })] }),
      },
    });
    const card = await screen.findByRole("article", { name: "Maple Bakery" });
    expect(within(card).getByRole("img", { name: "Facebook" })).toBeInTheDocument();
    expect(within(card).getByText("Facebook Pages API")).toBeInTheDocument();
    expect(within(card).getByText("@maplebakery")).toBeInTheDocument();
  });
});

describe("Website chat on Connections (C-183)", () => {
  const instagram = account({ id: "ig", display_name: "Maple Bakery", username: "maple" });
  const web = account({ id: "web", platform: "web", display_name: "Website chat", username: null });
  const widget = { enabled: true, allowed_domains: ["maple.test", "shop.maple.test"], conversations_today: 1 };

  function renderCard(items: ReturnType<typeof account>[], ws = workspace) {
    return renderWithApi(<ConnectionsPage />, {
      ws,
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items }),
        "GET /v1/w/:wid/widget": () => json(widget),
      },
    });
  }

  it("offers Set up without reading the settings, because reading them creates the channel", async () => {
    const { calls } = renderCard([instagram]);
    const card = await screen.findByRole("article", { name: "Website chat" });
    expect(card).toHaveTextContent("Not set up");
    expect(within(card).getByRole("link", { name: "Set up" })).toHaveAttribute("href", `/w/${workspace.slug}/connections/website`);
    expect(calls.some((call) => call.path.endsWith("/widget"))).toBe(false);
  });

  it("shows whether the chat is on, its sites and today's chats once the channel exists", async () => {
    renderCard([instagram, web]);
    const card = await screen.findByRole("article", { name: "Website chat" });
    expect(await within(card).findByText("2 sites · 1 chat today")).toBeInTheDocument();
    expect(within(card).getByText("On")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Manage" })).toBeInTheDocument();
  });

  it("a disconnected channel reads as not set up, and reading it doesn't bring it back", async () => {
    const { calls } = renderCard([instagram, { ...web, status: "disconnected" }]);
    const card = await screen.findByRole("article", { name: "Website chat" });
    expect(card).toHaveTextContent("Not set up");
    expect(calls.some((call) => call.path.endsWith("/widget"))).toBe(false);
  });

  it("is on the page with no accounts connected", async () => {
    renderCard([]);
    expect(await screen.findByRole("article", { name: "Website chat" })).toBeInTheDocument();
  });

  it("agents don't see it, and their browser never asks for the settings", async () => {
    const { calls } = renderCard([instagram, web], { ...workspace, role: "agent" });
    await screen.findByRole("article", { name: "Maple Bakery" });
    expect(screen.queryByRole("article", { name: "Website chat" })).toBeNull();
    expect(calls.some((call) => call.path.endsWith("/widget"))).toBe(false);
  });

  it("follows the search and the filters, and their counts", async () => {
    const user = userEvent.setup();
    renderCard([instagram, web]);
    const filters = await screen.findByRole("radiogroup", { name: "Show accounts" });
    await within(await screen.findByRole("article", { name: "Website chat" })).findByText("On");
    await user.click(within(filters).getByRole("radio", { name: /Sandboxes/ }));
    expect(screen.queryByRole("article", { name: "Website chat" })).toBeNull();
    await user.click(within(filters).getByRole("radio", { name: /Connected/ }));
    expect(within(filters).getByRole("radio", { name: /Connected/ })).toHaveTextContent("2");
    expect(screen.getByRole("article", { name: "Website chat" })).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox", { name: "Search accounts" }), "website");
    expect(screen.getByRole("article", { name: "Website chat" })).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: "Maple Bakery" })).toBeNull();
  });
});

describe("connecting YouTube", () => {
  const withFeature = { ...workspace, features: ["youtube" as const] };
  const channels = [{ channel_id: "UC1", title: "Maple Bakery", handle: "@maplebakery", avatar_url: null, connected: false }];

  it("Add account lists YouTube channel only when the workspace has the feature", async () => {
    const user = userEvent.setup();
    const handlers = { "GET /v1/w/:wid/social-accounts": () => json({ items: [account()] }) };
    const off = renderWithApi(<ConnectionsPage />, { handlers });
    await user.click(await screen.findByRole("button", { name: /Add account/ }));
    expect(await screen.findByRole("menuitem", { name: /Facebook/ })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /YouTube/ })).toBeNull();
    off.unmount();

    renderWithApi(<ConnectionsPage />, { handlers, ws: withFeature });
    await user.click(await screen.findByRole("button", { name: /Add account/ }));
    expect(await screen.findByRole("menuitem", { name: /YouTube channel/ })).toBeInTheDocument();
  });

  it("Add account to YouTube asks the API to start, and a refusal is a toast", async () => {
    const user = userEvent.setup();
    const { calls } = renderWithApi(<ConnectionsPage />, {
      ws: withFeature,
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items: [account()] }),
        "POST /v1/w/:wid/social-accounts/youtube/connect": () =>
          problem(503, "service_unavailable", "YouTube connections are not configured."),
      },
    });
    await user.click(await screen.findByRole("button", { name: /Add account/ }));
    await user.click(await screen.findByRole("menuitem", { name: /YouTube channel/ }));
    await waitFor(() => expect(calls.some((c) => c.path === "/v1/w/w1/social-accounts/youtube/connect")).toBe(true));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("opens the channel dialog with the nonce Google sent back, and drops it from the address", async () => {
    nav.search = "youtube=n0nce";
    const { calls } = renderWithApi(<ConnectionsPage />, {
      ws: withFeature,
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items: [] }),
        "POST /v1/w/:wid/social-accounts/youtube/channels": () => json({ items: channels }),
      },
    });
    expect(await screen.findByRole("radiogroup", { name: "Your YouTube channels" })).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/youtube/channels"))?.body).toEqual({ nonce: "n0nce" });
    expect(nav.replace).toHaveBeenCalledWith("/w/maple/connections", { scroll: false });
  });

  it("a cancelled Google sign-in is explained, and nothing starts on its own", async () => {
    nav.search = "error=access_denied&platform=youtube";
    const { calls } = renderWithApi(<ConnectionsPage />, {
      ws: withFeature,
      handlers: { "GET /v1/w/:wid/social-accounts": () => json({ items: [] }) },
    });
    expect(await screen.findByText("Connection cancelled")).toBeInTheDocument();
    expect(calls.filter((c) => c.path.endsWith("/connect"))).toEqual([]);
  });
});

describe("connecting Telegram (C-239)", () => {
  const ws = { ...workspace, features: ["telegram" as const] };
  const started = {
    url: "https://t.me/amplychat_bot?start=t0ken",
    qr: "data:image/svg+xml,%3Csvg/%3E",
    bot_username: "amplychat_bot",
    expires_at: "2026-12-26T12:00:00Z",
  };

  it("Add account lists Telegram only when the workspace has the feature", async () => {
    const user = userEvent.setup();
    const handlers = { "GET /v1/w/:wid/social-accounts": () => json({ items: [account()] }) };
    renderWithApi(<ConnectionsPage />, { handlers });
    await user.click(await screen.findByRole("button", { name: /Add account/ }));
    await screen.findByRole("menuitem", { name: /Facebook/ });
    expect(screen.queryByRole("menuitem", { name: /Telegram/ })).toBeNull();
  });

  it("shows the steps, then closes by itself when a new account connects", async () => {
    const user = userEvent.setup();
    const existing = account({ id: "t0", platform: "telegram", username: "oldshop", connected_at: "2026-12-01T00:00:00Z" });
    let items = [existing];
    renderWithApi(<ConnectionsPage />, {
      ws,
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items }),
        "POST /v1/w/:wid/social-accounts/telegram/connect": () => json(started),
      },
    });
    await user.click(await screen.findByRole("button", { name: /Add account/ }));
    await user.click(await screen.findByRole("menuitem", { name: /Telegram/ }));
    const dialog = await screen.findByRole("dialog", { name: "Connect Telegram" });
    expect(within(dialog).getByRole("link", { name: "Open Telegram" })).toHaveAttribute("href", started.url);
    expect(within(dialog).getByRole("img", { name: /QR code/ })).toHaveAttribute("src", started.qr);
    expect(toast.success).not.toHaveBeenCalled(); // the account that was there already doesn't count

    items = [existing, account({ id: "t1", platform: "telegram", username: "maplebakery", connected_at: "2026-12-26T11:00:00Z" })];
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("@maplebakery is connected"), { timeout: 4500 });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("a refusal is a toast, with no dialog", async () => {
    const user = userEvent.setup();
    renderWithApi(<ConnectionsPage />, {
      ws,
      handlers: {
        "GET /v1/w/:wid/social-accounts": () => json({ items: [account()] }),
        "POST /v1/w/:wid/social-accounts/telegram/connect": () => problem(503, "service_unavailable", "Not ready yet."),
      },
    });
    await user.click(await screen.findByRole("button", { name: /Add account/ }));
    await user.click(await screen.findByRole("menuitem", { name: /Telegram/ }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
