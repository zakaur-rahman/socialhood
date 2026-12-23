/**
 * Presentation of post analytics (FR-ANL-02; agent-architecture §6). The numbers are the API's:
 * these functions only format them, never derive new ones. Pure, tested directly.
 */
import type { AgeName, ExtraMetrics, MetricName, PostComparison, PostPerformance } from "@/lib/api/types";
import { formatPlural } from "@/lib/comments/format";

/** The age selector's options after "Now", youngest first. */
export const AGES: AgeName[] = ["1h", "6h", "12h", "24h", "72h", "7d", "30d"];

/** A Story is read at 1 h, 6 h and 23 h, before it goes down at 24 h (C-131). */
export const STORY_AGES: AgeName[] = ["1h", "6h", "23h"];

/** The age selector's options for a post of this media type. */
export function agesFor(mediaType: string | null | undefined): AgeName[] {
  return mediaType === "story" ? STORY_AGES : AGES;
}

export const AGE_LABEL: Record<AgeName, string> = {
  "1h": "1 h",
  "6h": "6 h",
  "12h": "12 h",
  "23h": "23 h",
  "24h": "24 h",
  "72h": "72 h",
  "7d": "7 d",
  "30d": "30 d",
  lifetime: "Lifetime",
};

const AGE_HOURS: Record<Exclude<AgeName, "lifetime">, number> = {
  "1h": 1,
  "6h": 6,
  "12h": 12,
  "23h": 23,
  "24h": 24,
  "72h": 72,
  "7d": 168,
  "30d": 720,
};

/** "at 24 h" or "lifetime", for sentences. */
export function atAge(age: AgeName): string {
  return age === "lifetime" ? "lifetime" : `at ${AGE_LABEL[age]}`;
}

/** The figures in the order the API lists them (MetricName). */
export const METRICS: MetricName[] = ["reach", "views", "likes", "comments", "shares", "saves", "engagement_rate"];

export const METRIC_LABEL: Record<MetricName, string> = {
  reach: "Reach",
  views: "Views",
  likes: "Likes",
  comments: "Comments",
  shares: "Shares",
  saves: "Saves",
  engagement_rate: "Engagement rate",
};

/** A figure only some posts have: Story replies and taps, Page post clicks. */
export type ExtraMetricName = keyof ExtraMetrics;

export const EXTRA_LABEL: Record<ExtraMetricName, string> = {
  replies: "Replies",
  taps_forward: "Taps forward",
  taps_back: "Taps back",
  swipes_forward: "Swipes forward",
  exits: "Exits",
  clicks: "Clicks",
  watch_minutes: "Watch time",
  avg_view_seconds: "Average view duration",
  avg_view_percent: "Average percent viewed",
  follows: "Follows",
  skip_rate: "Skip rate",
};

/** What a Story shows, in order (Meta gives no likes, comments or saves for a Story). */
export const STORY_FIGURES: (MetricName | ExtraMetricName)[] = [
  "reach",
  "views",
  "shares",
  "replies",
  "taps_forward",
  "taps_back",
  "swipes_forward",
  "exits",
];

/** Watch figures (YouTube videos, Instagram Reels) and follows; the API sends them when it has them. */
export const WATCH_FIGURES = ["watch_minutes", "avg_view_seconds", "avg_view_percent", "skip_rate", "follows"] as const;
export type WatchFigureName = (typeof WATCH_FIGURES)[number];

export const WATCH_LABEL: Record<WatchFigureName, string> = {
  watch_minutes: "Watch time",
  avg_view_seconds: "Average view duration",
  avg_view_percent: "Average percent viewed",
  skip_rate: "Skip rate",
  follows: "Follows",
};

/** `follows` is subscribers gained on YouTube. */
export function watchLabel(key: WatchFigureName, platform?: string | null): string {
  return key === "follows" && platform === "youtube" ? "Subscribers gained" : WATCH_LABEL[key];
}

export type Figure = { key: MetricName | ExtraMetricName | WatchFigureName; label: string; value: number | null };

/**
 * The figures a post's card shows, in order: a Story its own list; every other post the usual
 * seven, plus the clicks of a Facebook Page post when the API gave them.
 */
export function figuresOf(
  performance: Pick<PostPerformance, "media_type" | "metrics" | "extra_metrics">,
  platform?: string | null,
): Figure[] {
  const extra: Partial<Record<string, number | null>> = performance.extra_metrics ?? {};
  const metrics: Partial<Record<string, number | null>> = performance.metrics;
  const read = (key: string) => metrics[key] ?? extra[key] ?? null;
  const keys: (MetricName | ExtraMetricName)[] =
    performance.media_type === "story"
      ? STORY_FIGURES
      : [...METRICS, ...(extra.clicks != null ? (["clicks"] as ExtraMetricName[]) : [])];
  const base: Figure[] = keys.map((key) => ({
    key,
    label: key in EXTRA_LABEL ? EXTRA_LABEL[key as ExtraMetricName] : METRIC_LABEL[key as MetricName],
    value: read(key),
  }));
  const watch: Figure[] = WATCH_FIGURES.filter((key) => read(key) != null).map((key) => ({
    key,
    label: watchLabel(key, platform),
    value: read(key),
  }));
  return [...base, ...watch];
}

const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const MINUS = "−";

/** A figure as the API gave it: "1,204", "6.1%" (engagement rate is already a percentage), "—". */
export function formatMetric(metric: MetricName, value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return metric === "engagement_rate" ? `${whole.format(value)}%` : whole.format(value);
}

/** Minutes as "2 h 5 min", or "45 min" under an hour. */
export function formatWatchTime(minutes: number): string {
  const total = Math.round(minutes);
  const h = Math.floor(total / 60);
  return h > 0 ? `${whole.format(h)} h ${total % 60} min` : `${total} min`;
}

/** Seconds as "m:ss". */
export function formatDuration(seconds: number): string {
  const total = Math.round(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** A figure from `figuresOf`: engagement rate as a percentage, the rest as whole numbers, "—" when unknown. */
export function formatFigure(figure: Figure): string {
  if (figure.value == null) return "—";
  if (figure.key === "watch_minutes") return formatWatchTime(figure.value);
  if (figure.key === "avg_view_seconds") return formatDuration(figure.value);
  if (figure.key === "avg_view_percent" || figure.key === "skip_rate") return `${Math.round(figure.value)}%`;
  return figure.key === "engagement_rate" ? formatMetric("engagement_rate", figure.value) : formatMetric("reach", figure.value);
}

/** The API's diff_pct: "+18.4%", "−7%", "0%", or "—" when there is no median to compare with. */
export function formatDiff(diffPct: number | null | undefined): string {
  if (diffPct === null || diffPct === undefined) return "—";
  const text = whole.format(Math.abs(diffPct));
  if (text === "0") return "0%";
  return `${diffPct > 0 ? "+" : MINUS}${text}%`;
}

export type DiffTone = "up" | "down" | "flat" | "none";

export function diffTone(diffPct: number | null | undefined): DiffTone {
  if (diffPct === null || diffPct === undefined) return "none";
  if (whole.format(Math.abs(diffPct)) === "0") return "flat";
  return diffPct > 0 ? "up" : "down";
}

/** Screen-reader words for a difference: "18.4% above the median". */
export function diffWords(diffPct: number | null | undefined): string {
  const tone = diffTone(diffPct);
  if (tone === "none") return "no median to compare with";
  if (tone === "flat") return "the same as the median";
  return `${whole.format(Math.abs(diffPct as number))}% ${tone === "up" ? "above" : "below"} the median`;
}

/**
 * The note when the figures are at a younger age than asked for (the API's requested_age differs
 * from age): "This post hasn't reached 7 d yet, so these are its figures at 24 h."
 */
export function youngerNote(
  performance: Pick<PostPerformance, "requested_age" | "age" | "posted_at">,
  what: "figures" | "comparison",
  now: Date,
): string | null {
  const requested = performance.requested_age;
  if (!requested || requested === "lifetime" || requested === performance.age) return null;
  if (new Date(performance.posted_at).getTime() + AGE_HOURS[requested] * 3_600_000 <= now.getTime()) {
    return what === "figures"
      ? `Nothing was recorded at ${AGE_LABEL[requested]} for this post, so these are its figures ${atAge(performance.age)}.`
      : `Nothing was recorded at ${AGE_LABEL[requested]} for this post, so it's compared ${atAge(performance.age)}.`;
  }
  return what === "figures"
    ? `This post hasn't reached ${AGE_LABEL[requested]} yet, so these are its figures ${atAge(performance.age)}.`
    : `This post hasn't reached ${AGE_LABEL[requested]} yet, so it's compared ${atAge(performance.age)}.`;
}

/** "Compared with 8 earlier Reels at 24 h" (agent-architecture §6: the answer states the baseline size). */
export function baselineText(comparison: Pick<PostComparison, "age" | "baseline" | "baseline_size" | "post">): string {
  const { baseline, baseline_size: size } = comparison;
  const what = baseline.same_format ? formatPlural(comparison.post.media_type) : "posts";
  const noun = size === 1 ? singular(what) : what;
  const scope = baseline.kind === "previous" && baseline.n ? ` (of the last ${baseline.n})` : "";
  const when = comparison.age === "lifetime" ? ", on lifetime figures" : ` ${atAge(comparison.age)}`;
  return `Compared with ${size} earlier ${noun}${scope}${when}`;
}

/** "figures at 24 h" or "lifetime figures". */
function figuresAt(age: AgeName): string {
  return age === "lifetime" ? "lifetime figures" : `figures ${atAge(age)}`;
}

function singular(what: string): string {
  if (what === "Reels") return "Reel";
  if (what === "feed posts") return "feed post";
  return "post";
}

/** TR-AGT-05: fewer than 3 comparable posts. No conclusion is drawn. */
export function notEnoughHistory(comparison: Pick<PostComparison, "age" | "baseline_size" | "baseline" | "post">): string {
  const what = comparison.baseline.same_format ? formatPlural(comparison.post.media_type) : "posts";
  const size = comparison.baseline_size;
  const have =
    size === 0
      ? `No earlier ${what} have ${figuresAt(comparison.age)} yet`
      : `Only ${size} earlier ${size === 1 ? singular(what) : what} ${size === 1 ? "has" : "have"} ${figuresAt(comparison.age)}`;
  return `${have}. Comparisons need at least 3.`;
}
