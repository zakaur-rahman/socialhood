import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useMe } from "@/lib/api/queries";
import { json, renderWithApi, workspace, type Call } from "@/test/api";

import WorkspaceLayout from "./layout";
import WorkspaceSettingsPage from "./settings/workspace/page";

const nav = vi.hoisted(() => ({ slug: "", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useParams: () => ({ slug: nav.slug }),
  usePathname: () => `/w/${nav.slug}/settings/workspace`,
  useRouter: () => ({ push: vi.fn(), replace: nav.replace }),
}));
vi.mock("@/components/shell/AppShell", () => ({ AppShell: ({ children }: { children: ReactNode }) => <>{children}</> }));
vi.mock("@/components/shell/PostHogAnalytics", () => ({ PostHogWorkspace: () => null }));
vi.mock("@/lib/realtime/use-workspace-events", () => ({ useWorkspaceEvents: () => undefined }));

beforeEach(() => {
  nav.slug = workspace.slug;
  nav.replace.mockClear();
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Asia/Kolkata", "Europe/London"]);
});

/** The app's shell reads /v1/me, which a save reloads too, after the workspace list. */
function Me() {
  useMe();
  return null;
}

function renderSettings() {
  let saved = {
    ...workspace,
    features: [],
    timezone: "Asia/Kolkata",
    reply_language: "auto",
    status: "active",
    role: "owner",
    automation_disclosure: null,
    checklist_dismissed_at: null,
    created_at: "2026-09-01T00:00:00Z",
    member_count: 1,
    posts_need_approval: false,
  };
  return renderWithApi(
    <>
      <Me />
      <WorkspaceLayout>
        <WorkspaceSettingsPage />
      </WorkspaceLayout>
    </>,
    {
      handlers: {
        "GET /v1/me": async () => {
          await new Promise((resolve) => setTimeout(resolve, 100));
          return json({ workspaces: [{ ...workspace, slug: saved.slug }] });
        },
        "GET /v1/workspaces": () => json({ items: [{ ...workspace, slug: saved.slug }] }),
        "GET /v1/w/:wid": () => json(saved),
        "GET /v1/w/:wid/social-accounts": () => json({ items: [] }),
        "PATCH /v1/w/:wid": (call: Call) => {
          saved = { ...saved, ...(call.body as object) };
          return json(saved);
        },
      },
    },
  );
}

describe("workspace layout", () => {
  it("changing the workspace's URL goes to the new address, never to Workspace not found", async () => {
    const user = userEvent.setup();
    renderSettings();
    const url = await screen.findByLabelText("URL");
    await user.clear(url);
    await user.type(url, "maple-two");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(nav.replace).toHaveBeenCalledWith("/w/maple-two/settings/workspace"));
    expect(screen.queryByText("Workspace not found")).not.toBeInTheDocument();
  });

  it("an address that isn't one of the user's workspaces is not found", async () => {
    nav.slug = "someone-else";
    renderSettings();
    expect(await screen.findByText("Workspace not found")).toBeInTheDocument();
  });
});
