import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { PostInsights } from "@/lib/api/types";
import { account, json, performance, postDetail, renderWithApi } from "@/test/api";

import { PostInsightsTab } from "./PostInsightsTab";

function insights(overrides: Partial<PostInsights> = {}): PostInsights {
  return {
    status: "ok",
    performance: performance({ age: "lifetime", requested_age: "lifetime" }),
    totals: { watch_minutes: 600, follows: 14, unfollows: 2, dislikes: 3, paid_views: 0 },
    views_over_time: [
      { age: "1h", hours: 1, views: 120, typical: 80 },
      { age: "24h", hours: 24, views: 2100, typical: 900 },
      { age: "now", hours: 44, views: 3100, typical: null },
    ],
    typical_posts: 5,
    rates_age: "24h",
    rates: [
      { rate: "like_rate", value: 5.8, typical: 3 },
      { rate: "skip_rate", value: 61, typical: 40 },
    ],
    retention: [100, 70, 45],
    retention_rank: 62,
    days: [],
    breakdowns: [
      { name: "sources", of: "post", unit: "count", rows: [{ key: "SHORTS", value: 2000 }, { key: "YT_SEARCH", value: 300 }] },
      { name: "countries", of: "post", unit: "count", rows: [{ key: "IN", value: 1500 }] },
      { name: "ages", of: "post", unit: "percent", rows: [{ key: "25-34", value: 48.2 }] },
    ],
    ...overrides,
  };
}

function setup(data: PostInsights, platform: "youtube" | "instagram" = "youtube") {
  return renderWithApi(
    <PostInsightsTab wid="w1" post={postDetail({ media_type: "video" })} account={account({ platform })} slug="maple" timeZone="Asia/Kolkata" now={new Date("2026-09-29T08:00:00Z")} />,
    { handlers: { "GET /v1/w/:wid/analytics/posts/:id/insights": () => json(data) } },
  );
}

const region = (name: string) => screen.getByRole("region", { name });

describe("a post's Insights tab (C-234)", () => {
  it("shows the overview: totals, views against the typical post, rates, retention and sources", async () => {
    setup(insights());
    await screen.findByTestId("post-insights-tab");
    const summary = region("Summary");
    expect(within(summary).getByText("Views").nextElementSibling).toHaveTextContent("3,100");
    expect(within(summary).getByText("Subscribers gained").nextElementSibling).toHaveTextContent("14");
    // No views came from ads, so there is no tile that says 0.
    expect(within(summary).queryByText("Views from ads")).toBeNull();
    expect(region("Views over time")).toHaveTextContent("against the middle of your last 5 videos");
    expect(region("What affects your views")).toHaveTextContent("Higher than typical (3%)");
    expect(region("How long people watched")).toHaveTextContent("better than average");
    expect(region("Where views came from")).toHaveTextContent("Shorts feed");
    expect(region("Where views came from")).toHaveTextContent("YouTube search");
  });

  it("keeps the breakdowns that answer one question in one card, one at a time", async () => {
    const user = userEvent.setup();
    setup(insights({ breakdowns: [
      { name: "sources", of: "post", unit: "count", rows: [{ key: "SHORTS", value: 2000 }] },
      { name: "search_terms", of: "post", unit: "count", rows: [{ key: "linen dress", value: 120 }] },
      { name: "devices", of: "post", unit: "percent", rows: [{ key: "MOBILE", value: 88 }] },
    ] }));
    await screen.findByTestId("post-insights-tab");
    expect(screen.queryByRole("region", { name: "YouTube searches that led here" })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Searches" }));
    expect(region("YouTube searches that led here")).toHaveTextContent("linen dress");
    expect(screen.queryByRole("region", { name: "Where views came from" })).toBeNull();
    // The only one of its kind needs no control.
    expect(region("Devices")).toHaveTextContent("Mobile");
    expect(screen.queryByRole("radio", { name: "Devices" })).toBeNull();
  });

  it("a higher skip rate reads as bad and a higher like rate as good", async () => {
    setup(insights());
    await screen.findByTestId("post-insights-tab");
    const verdict = (rate: string) => within(document.querySelector(`[data-rate="${rate}"]`) as HTMLElement).getByText(/than typical/);
    expect(verdict("like_rate")).toHaveClass("text-success");
    expect(verdict("skip_rate")).toHaveClass("text-danger-fg");
  });

  it("splits the audience one way at a time", async () => {
    const user = userEvent.setup();
    setup(insights());
    await user.click(await screen.findByRole("tab", { name: "Audience" }));
    expect(region("Who watched")).toHaveTextContent("25-34");
    await user.click(screen.getByRole("radio", { name: "Country" }));
    await waitFor(() => expect(region("Who watched")).toHaveTextContent("India"));
  });

  it("says Instagram's audience is the whole account's, not this post's", async () => {
    const user = userEvent.setup();
    setup(insights({ breakdowns: [{ name: "ages", of: "followers", unit: "count", rows: [{ key: "18-24", value: 900 }] }] }), "instagram");
    await user.click(await screen.findByRole("tab", { name: "Audience" }));
    expect(region("Your account's audience")).toHaveTextContent("Instagram doesn't say who watched one post, so this is your whole account.");
  });

  it("says why parts are missing, and leaves them out instead of showing 0", async () => {
    setup(insights({ status: "too_early", retention: [], breakdowns: [], rates: [], totals: {} }));
    await screen.findByTestId("post-insights-tab");
    expect(screen.getByText(/about two days after a video is published/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "How long people watched" })).toBeNull();
    expect(screen.queryByText("Watch time")).toBeNull();
  });

  it("offers to reconnect when the account gave no access", async () => {
    setup(insights({ status: "permission", breakdowns: [] }));
    expect(await screen.findByRole("link", { name: "Reconnect" })).toHaveAttribute("href", "/w/maple/connections");
  });
});
