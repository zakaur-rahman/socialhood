import { describe, expect, it } from "vitest";

import { comparison, performance } from "@/test/api";

import {
  agesFor,
  AGES,
  atAge,
  baselineText,
  diffTone,
  diffWords,
  figuresOf,
  formatDuration,
  formatWatchTime,
  formatDiff,
  formatFigure,
  formatMetric,
  notEnoughHistory,
  youngerNote,
} from "./format";

describe("figures are the API's, only formatted (FR-ANL-02)", () => {
  it("offers every snapshot window and lifetime", () => {
    expect(AGES).toEqual(["1h", "6h", "12h", "24h", "72h", "7d", "30d"]);
    expect(atAge("24h")).toBe("at 24 h");
    expect(atAge("7d")).toBe("at 7 d");
    expect(atAge("lifetime")).toBe("lifetime");
  });

  it("formats counts and the engagement rate, and never shows an unknown as 0", () => {
    expect(formatMetric("reach", 12_400)).toBe("12,400");
    expect(formatMetric("engagement_rate", 6.1)).toBe("6.1%");
    expect(formatMetric("reach", 1050.5)).toBe("1,050.5");
    expect(formatMetric("saves", 0)).toBe("0");
    expect(formatMetric("views", null)).toBe("—");
    expect(formatMetric("views", undefined)).toBe("—");
  });

  it("formats the API's difference with its sign, and says it in words", () => {
    expect(formatDiff(18.12)).toBe("+18.1%");
    expect(formatDiff(-7)).toBe("−7%");
    expect(formatDiff(0.01)).toBe("0%");
    expect(formatDiff(null)).toBe("—");
    expect(diffTone(18)).toBe("up");
    expect(diffTone(-3)).toBe("down");
    expect(diffTone(0)).toBe("flat");
    expect(diffTone(null)).toBe("none");
    expect(diffWords(18.12)).toBe("18.1% above the median");
    expect(diffWords(-7)).toBe("7% below the median");
    expect(diffWords(null)).toBe("no median to compare with");
  });
});

describe("the age used is always stated (agent-architecture §6)", () => {
  it("says when a younger post is shown at the age it has reached", () => {
    const now = new Date("2026-09-29T08:00:00Z"); // 44 h after the fixture went out
    expect(youngerNote(performance({ requested_age: "7d", age: "24h" }), "figures", now)).toBe(
      "This post hasn't reached 7 d yet, so these are its figures at 24 h.",
    );
    expect(youngerNote(performance({ requested_age: "7d", age: "24h" }), "comparison", now)).toBe(
      "This post hasn't reached 7 d yet, so it's compared at 24 h.",
    );
    expect(youngerNote(performance({ requested_age: "24h", age: "24h" }), "figures", now)).toBeNull();
    expect(youngerNote(performance({ requested_age: null, age: "6h" }), "figures", now)).toBeNull();
    // Old enough, but nothing was recorded at that age.
    expect(youngerNote(performance({ requested_age: "12h", age: "6h" }), "figures", now)).toBe(
      "Nothing was recorded at 12 h for this post, so these are its figures at 6 h.",
    );
  });

  it("states the baseline size and format", () => {
    expect(baselineText(comparison())).toBe("Compared with 8 earlier feed posts (of the last 10) at 24 h");
    expect(
      baselineText(
        comparison({
          post: performance({ media_type: "reel" }),
          baseline_size: 1,
          age: "lifetime",
          baseline: { kind: "range", since: "2026-09-01", until: "2026-09-28", same_format: true, post_ids: [] },
        }),
      ),
    ).toBe("Compared with 1 earlier Reel, on lifetime figures");
  });

  it("explains not enough history with the size found", () => {
    expect(notEnoughHistory(comparison({ baseline_size: 2, enough_history: false }))).toBe(
      "Only 2 earlier feed posts have figures at 24 h. Comparisons need at least 3.",
    );
    expect(notEnoughHistory(comparison({ baseline_size: 1, enough_history: false }))).toBe(
      "Only 1 earlier feed post has figures at 24 h. Comparisons need at least 3.",
    );
    expect(notEnoughHistory(comparison({ baseline_size: 0, enough_history: false }))).toBe(
      "No earlier feed posts have figures at 24 h yet. Comparisons need at least 3.",
    );
  });
});

describe("Story and Page post figures (C-131)", () => {
  it("reads a Story at 1 h, 6 h and 23 h", () => {
    expect(agesFor("story")).toEqual(["1h", "6h", "23h"]);
    expect(agesFor("image")).toEqual(AGES);
    expect(atAge("23h")).toBe("at 23 h");
  });

  it("lists a Story's own figures, replies and taps included", () => {
    const story = performance({
      media_type: "story",
      age: "23h",
      metrics: { reach: 900, views: 1100, likes: null, comments: null, shares: 7, saves: null, engagement_rate: null },
      extra_metrics: { replies: 5, taps_forward: 700, taps_back: 80, swipes_forward: 40, exits: 60, clicks: null },
    });
    const figures = figuresOf(story);
    expect(figures.map((figure) => figure.label)).toEqual([
      "Reach",
      "Views",
      "Shares",
      "Replies",
      "Taps forward",
      "Taps back",
      "Swipes forward",
      "Exits",
    ]);
    expect(figures.map(formatFigure)).toEqual(["900", "1,100", "7", "5", "700", "80", "40", "60"]);
  });

  it("adds a Page post's clicks to the usual figures, and nothing for a post without them", () => {
    expect(figuresOf(performance()).map((figure) => figure.key)).not.toContain("clicks");
    const page = performance({ extra_metrics: { replies: null, taps_forward: null, taps_back: null, swipes_forward: null, exits: null, clicks: 31 } });
    const figures = figuresOf(page);
    expect(figures[figures.length - 1]).toMatchObject({ key: "clicks", label: "Clicks", value: 31 });
  });
});

describe("YouTube watch figures", () => {
  const watch = performance({
    extra_metrics: { ...performance().extra_metrics, watch_minutes: 125, avg_view_seconds: 95, avg_view_percent: 42, follows: 12 },
  });

  it("appear only when the API gives them, and follows reads as subscribers on YouTube", () => {
    expect(figuresOf(performance()).map((figure) => figure.key)).not.toContain("watch_minutes");
    const figures = figuresOf(watch, "youtube");
    expect(figures.slice(-4).map((figure) => figure.label)).toEqual([
      "Watch time",
      "Average view duration",
      "Average percent viewed",
      "Subscribers gained",
    ]);
    expect(figures.slice(-4).map(formatFigure)).toEqual(["2 h 5 min", "1:35", "42%", "12"]);
    expect(figuresOf(watch, "instagram").at(-1)?.label).toBe("Follows");
  });

  it("formats short times", () => {
    expect(formatWatchTime(45)).toBe("45 min");
    expect(formatDuration(5)).toBe("0:05");
  });
});
