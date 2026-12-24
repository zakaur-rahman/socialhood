import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { problem, renderWithApi } from "@/test/api";

import { HelpDialog } from "./HelpDialog";

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  usePathname: () => "/w/maple/schedule",
}));

function Host() {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button onClick={() => setOpen(true)}>Help</button>
      <HelpDialog open={open} onOpenChange={setOpen} />
    </>
  );
}

const box = () => screen.getByRole("textbox", { name: "What's on your mind?" });

describe("the Help box (C-237)", () => {
  it("sends the message with its kind and page, then closes", async () => {
    const user = userEvent.setup();
    const { calls } = renderWithApi(<Host />, { handlers: { "POST /v1/w/:wid/help-messages": () => new Response(null, { status: 204 }) } });
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Problem" }));
    await user.type(box(), "The calendar is empty");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ kind: "problem", message: "The calendar is empty", page: "/w/maple/schedule" });
  });

  it("keeps what was typed when sending fails or the box is closed", async () => {
    const user = userEvent.setup();
    renderWithApi(<Host />, { handlers: { "POST /v1/w/:wid/help-messages": () => problem(503, "service_unavailable") } });
    await user.type(box(), "Dark charts");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    expect(box()).toHaveValue("Dark charts");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.click(screen.getByRole("button", { name: "Help" }));
    expect(box()).toHaveValue("Dark charts");
  });

  it("gives focus back to Help when it closes", async () => {
    const user = userEvent.setup();
    renderWithApi(<Host />);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Help" }));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.getByRole("button", { name: "Help" })).toHaveFocus());
  });
});
