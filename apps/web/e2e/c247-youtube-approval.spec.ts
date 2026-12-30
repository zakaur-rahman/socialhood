import { expect, test, unique } from "./support/fixtures";
import { requireStack } from "./support/env";

/**
 * C-247: a YouTube post from an AI app (MCP) waits in Amplychat. A person answers the two questions
 * YouTube asks and approves it there; the sandbox channel then takes the video, with no Google call.
 */
test("C-247 a YouTube post from an AI app goes out only after an approval in Amplychat", async ({
  page,
  api,
  youtube,
}) => {
  const { workspace, account } = youtube;
  await api.setPlan(workspace.id, "max");
  const video = await api.videoAsset(workspace.id);
  const { key } = await api.call<{ key: string }>("POST", `/v1/w/${workspace.id}/api-keys`, {
    name: "Claude",
    scopes: ["posts:write", "posts:read"],
  });
  const title = unique("Croissants in 30 seconds");
  const response = await fetch(`${requireStack().E2E_API_URL}/mcp`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${key}`,
      "Content-Type": "application/json",
      Accept: "application/json, text/event-stream",
    },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: {
        name: "create_youtube_post",
        arguments: {
          channel: account.username ?? account.display_name,
          media_id: video.id,
          title,
          description: "Butter, flour and patience.",
          format: "short",
          publish_at: "now",
        },
      },
    }),
  });
  const answer = await response.text();
  expect(answer).toContain("waiting for approval");
  const postId = /"post_id\\*":\s*\\*"([0-9a-f-]{36})/.exec(answer)?.[1];

  await page.goto(`/w/${workspace.slug}/schedule/${postId}`);
  const approval = page.getByTestId("approval-panel");
  await expect(page.getByRole("article", { name: "YouTube preview" }).getByLabel("Video")).toBeVisible();
  const approve = approval.getByRole("button", { name: /^Approve/ });
  await expect(approve).toBeDisabled();
  await approval.getByRole("group", { name: "Is this video made for kids?" }).getByRole("radio", { name: "No" }).check();
  await approval.getByRole("group", { name: /realistic AI-made or altered content/ }).getByRole("radio", { name: "No" }).check();
  await approve.click();
  await expect(page.getByText(/^(Published|Scheduled on YouTube)/).first()).toBeVisible({ timeout: 60_000 });
});
