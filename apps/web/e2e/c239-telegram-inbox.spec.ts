import { expect, test, unique } from "./support/fixtures";

/**
 * C-239: the Telegram inbox on the sandbox (no Telegram call): a customer's chat arrives live, is
 * answered, and Connections offers Telegram with its steps. The real connect needs our bot; it is
 * covered by the API's integration tests (tests/integration/test_telegram.py).
 */
test.describe("C-239 Telegram inbox", () => {
  test("a Telegram chat arrives, is analysed and answered", async ({ page, api, workspace }) => {
    const account = await api.connectSandbox(workspace.id, "telegram");
    await page.goto(`/w/${workspace.slug}/inbox`);
    await expect(page.getByRole("heading", { name: "Inbox", level: 1 })).toBeVisible();
    const text = unique("Do you deliver on Sunday?");
    await api.inbound(workspace.id, { accountId: account.id, kind: "dm", text, fromId: "90210001" });
    await page.getByRole("list", { name: "Conversations" }).getByRole("link").filter({ hasText: text }).click();
    const log = page.getByRole("log", { name: /^Messages with / });
    await expect(log.getByText(text)).toBeVisible();
    await expect(log.getByRole("group", { name: "AI analysis" })).toBeVisible();

    const reply = unique("Yes, until 2 pm");
    const composer = page.getByRole("textbox", { name: /^Reply to / });
    await composer.fill(reply);
    await composer.press("Enter");
    const bubble = log.locator("[data-direction='outbound']").filter({ hasText: reply });
    await expect(bubble.getByRole("img", { name: "Sent" })).toBeVisible();

    // C-240: change the sent reply, then take it back.
    const row = log.locator("[data-direction='outbound']");
    await row.hover();
    await row.getByRole("button", { name: "Edit" }).click();
    const edited = unique("Yes, until 3 pm");
    await page.getByRole("dialog", { name: "Edit message" }).getByRole("textbox", { name: "Message" }).fill(edited);
    await page.getByRole("button", { name: "Save" }).click();
    await expect(row.getByText(edited)).toBeVisible();
    await expect(row.getByText("Edited ·")).toBeVisible();
    await row.hover();
    await row.getByRole("button", { name: "Unsend" }).click();
    await page.getByRole("alertdialog", { name: "Unsend this message?" }).getByRole("button", { name: "Unsend" }).click();
    await expect(row.getByText("Message unsent")).toBeVisible();
  });

  test("Connections offers Telegram and shows what to do there", async ({ page, api, workspace }) => {
    const account = await api.connectSandbox(workspace.id, "telegram");
    await page.route("**/social-accounts/telegram/connect", (route) =>
      route.fulfill({
        json: {
          url: "https://t.me/amplychat_bot?start=e2e",
          qr: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1 1'/%3E",
          bot_username: "amplychat_bot",
          expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        },
        headers: { "access-control-allow-origin": new URL(page.url()).origin, "access-control-allow-credentials": "true" },
      }),
    );
    await page.goto(`/w/${workspace.slug}/settings/connections`);
    const card = page.getByRole("article", { name: account.display_name ?? "Telegram account" });
    await expect(card.getByText("Telegram Bot API")).toBeVisible();
    await expect(card.getByText("AI replies")).toBeVisible();
    await page.getByRole("button", { name: "Add account", exact: true }).click();
    await page.getByRole("menuitem", { name: /Telegram/ }).click();
    const dialog = page.getByRole("dialog", { name: "Connect Telegram" });
    await expect(dialog.getByRole("link", { name: "Open Telegram" })).toHaveAttribute("href", /t\.me\/amplychat_bot/);
  });
});
