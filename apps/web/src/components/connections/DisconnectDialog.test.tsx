import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { DisconnectDialog } from "./DisconnectDialog";

it("says a YouTube channel's data is deleted within 7 days (C-242)", () => {
  render(<DisconnectDialog handle="@shop" youtube pending={false} open onOpenChange={vi.fn()} onConfirm={vi.fn()} />);
  expect(screen.getByText(/deleted within 7 days/)).toBeInTheDocument();
  expect(screen.queryByText(/stay here for reference/)).not.toBeInTheDocument();
});
