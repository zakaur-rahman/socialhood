import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import SignUpPage from "./page";

vi.mock("@/components/auth/AuthShell", () => ({
  AuthShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main>,
}));
vi.mock("@/components/auth/ThemedClerk", () => ({
  ThemedSignUp: ({ unsafeMetadata }: { unsafeMetadata?: object }) => (
    <div data-testid="sign-up" data-metadata={JSON.stringify(unsafeMetadata ?? null)} />
  ),
}));

const metadataFor = async (query: Record<string, string | string[] | undefined>) => {
  render(await SignUpPage({ searchParams: Promise.resolve(query) }));
  return JSON.parse(screen.getByTestId("sign-up").dataset.metadata ?? "null");
};

describe("sign-up page: where a sign-up came from (C-228)", () => {
  it("hands the cleaned campaign tags to Clerk, which saves them on the new user", async () => {
    const query = { utm_source: "linkedin", utm_campaign: "post1", utm_medium: "<b>", redirect_url: "/app?plan=pro" };
    expect(await metadataFor(query)).toEqual({ utm_source: "linkedin", utm_campaign: "post1" });
  });

  it("passes nothing when the link has no tags, so sign-up works as before", async () => {
    expect(await metadataFor({})).toBeNull();
  });
});
