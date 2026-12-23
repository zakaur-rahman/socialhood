"use client";

import { AlertTriangle, RotateCw } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useState } from "react";

import { Alert, AlertAction, AlertDescription } from "@/components/ui/alert";
import { Card, CardInset } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { usePostComparison, usePostPerformance } from "@/lib/api/queries";
import type { AgeName, MetricComparison, PostComparison, PostPerformance, SocialAccount } from "@/lib/api/types";
import {
  AGE_LABEL,
  agesFor,
  atAge,
  baselineText,
  diffTone,
  diffWords,
  figuresOf,
  formatDiff,
  formatFigure,
  formatMetric,
  METRIC_LABEL,
  notEnoughHistory,
  youngerNote,
} from "@/lib/analytics/format";
import { accountLabel } from "@/lib/automations/accounts";
import { errorMessage } from "@/lib/copy";
import { formatDayTime } from "@/lib/tz";
import { cn } from "@/lib/utils";
import { EYEBROW, ITEM_TITLE } from "@/styles/tokens";

const TONE_TEXT = {
  up: "text-success",
  down: "text-danger-fg",
  flat: "text-fg-secondary",
  none: "text-fg-secondary",
} as const;

function InlineError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <Alert
      tone="danger"
      icon={<AlertTriangle />}
      action={
        <AlertAction onClick={onRetry}>
          <RotateCw aria-hidden /> Try again
        </AlertAction>
      }
    >
      {errorMessage(error)}
    </Alert>
  );
}

function Figures({
  performance,
  account,
  slug,
  timeZone,
  now,
}: {
  performance: PostPerformance;
  account: SocialAccount | undefined;
  slug: string;
  timeZone: string;
  now: Date;
}) {
  const { metrics } = performance;
  const younger = youngerNote(performance, "figures", now);
  const figures = figuresOf(performance, account?.platform);
  const anyMissing = figures.some((figure) => figure.value == null);
  const handle = account ? accountLabel(account) : "This account";
  const platform = account?.platform === "facebook" ? "Facebook" : account?.platform === "youtube" ? "YouTube" : "Instagram";
  const story = performance.media_type === "story";

  return (
    <div className="space-y-3" data-testid="post-figures">
      {!performance.insights_granted ? (
        <Alert
          tone="warning"
          icon={<AlertTriangle />}
          data-testid="insights-unavailable"
          action={
            <AlertAction asChild>
              <Link href={`/w/${slug}/connections` as Route}>Reconnect</Link>
            </AlertAction>
          }
        >
          <AlertDescription className="text-xs">
            {handle} didn&apos;t give Amplychat permission to read insights, so reach, views, shares
            {story ? " and replies" : " and saves"} aren&apos;t available. Reconnect to allow it.
          </AlertDescription>
        </Alert>
      ) : null}

      {performance.captured_at ? (
        <>
          <p className="text-xs text-fg-secondary" data-testid="figures-age">
            {performance.age === "lifetime" ? "Latest figures" : `Figures ${atAge(performance.age)} after posting`} ·
            Read <time dateTime={performance.captured_at}>{formatDayTime(performance.captured_at, timeZone, now)}</time>
          </p>
          {younger ? <p className="text-xs text-fg-secondary">{younger}</p> : null}
          <dl className="grid grid-cols-2 gap-2">
            {figures.map((figure) => (
              <CardInset
                key={figure.key}
                padding="compact"
                className={cn(figure.key === "engagement_rate" && "col-span-2")}
                data-metric={figure.key}
              >
                <dt className="text-xs text-fg-secondary">{figure.label}</dt>
                <dd className="text-lg font-semibold tabular-nums">{formatFigure(figure)}</dd>
              </CardInset>
            ))}
          </dl>
          {performance.insights_granted && !performance.insights_final && metrics.reach != null ? (
            <p className="text-xs text-fg-secondary">{platform} can take up to 48 h to settle these numbers.</p>
          ) : null}
          {anyMissing && performance.insights_granted ? (
            <p className="text-xs text-fg-secondary">— means {platform} has no figure for this post{performance.age === "lifetime" ? "" : " at this age"}.</p>
          ) : null}
        </>
      ) : (
        <div className="space-y-1 text-sm" data-testid="no-figures">
          <p className="font-medium">No figures yet</p>
          <p className="text-xs text-fg-secondary">
            {story
              ? "Amplychat reads a Story's figures 1 h, 6 h and 23 h after it's published, before it goes down at 24 h."
              : "Amplychat reads a post's figures 1 h, 6 h, 12 h, 24 h, 72 h, 7 days and 30 days after it's published."}{" "}
            Posts published before you connected have figures only from then on.
          </p>
        </div>
      )}
    </div>
  );
}

function MetricRow({ row, baselineSize }: { row: MetricComparison; baselineSize: number }) {
  const tone = diffTone(row.diff_pct);
  return (
    <li className="flex items-start justify-between gap-3 py-2" data-metric={row.metric}>
      <div className="min-w-0">
        <p className="text-sm">{METRIC_LABEL[row.metric]}</p>
        <p className="text-xs text-fg-secondary">
          {formatMetric(row.metric, row.value)} vs median {formatMetric(row.metric, row.baseline_median)}
          {row.sample_size !== baselineSize ? ` of ${row.sample_size} ${row.sample_size === 1 ? "post" : "posts"}` : ""}
        </p>
      </div>
      <p className={cn("shrink-0 text-sm font-medium tabular-nums", TONE_TEXT[tone])} data-tone={tone}>
        <span aria-hidden>{formatDiff(row.diff_pct)}</span>
        <span className="sr-only">{diffWords(row.diff_pct)}</span>
      </p>
    </li>
  );
}

function Comparison({ comparison, now }: { comparison: PostComparison; now: Date }) {
  if (!comparison.enough_history) {
    return (
      <div className="space-y-1" data-testid="not-enough-history">
        <p className="text-sm font-medium">Not enough history</p>
        <p className="text-xs text-fg-secondary">{notEnoughHistory(comparison)}</p>
        <p className="text-xs text-fg-secondary">
          Posts published before you connected have no early figures, so comparisons fill in as you post.
        </p>
      </div>
    );
  }
  const younger = youngerNote(comparison.post, "comparison", now);
  return (
    <div className="space-y-2" data-testid="comparison">
      <p className="text-xs text-fg-secondary" data-testid="baseline">
        {baselineText(comparison)}
      </p>
      {younger ? <p className="text-xs text-fg-secondary">{younger}</p> : null}
      <ul className="divide-y divide-line-subtle" aria-label="Difference from the median">
        {comparison.metrics.map((row) => (
          <MetricRow key={row.metric} row={row} baselineSize={comparison.baseline_size} />
        ))}
      </ul>
    </div>
  );
}

/**
 * FR-ANL-02 on the post detail: the post's figures right now, read from the platform on opening
 * (C-233), or at an age the member picks (the age used is always stated), and
 * the comparison with the account's earlier posts at the same age (agent-architecture §6: baseline
 * size, "not enough history" below 3, per-metric difference). Numbers are shown as the API gives
 * them; nothing is computed here.
 */
export function PostPerformanceCard({
  wid,
  postId,
  account,
  slug,
  timeZone,
  now,
}: {
  wid: string;
  postId: string;
  account: SocialAccount | undefined;
  slug: string;
  timeZone: string;
  now: Date;
}) {
  const [age, setAge] = useState<AgeName | "now">("now");
  const performance = usePostPerformance(wid, postId, age);
  // "Now" has no equal age to compare at: the API picks the latest window the post has reached.
  const comparison = usePostComparison(wid, postId, age === "now" ? null : age);

  return (
    <Card asChild className="space-y-4">
      <section aria-labelledby="post-performance-heading">
        <div className="flex items-center justify-between gap-2">
          <h2 id="post-performance-heading" className={EYEBROW}>
            Performance
          </h2>
          <Select value={age} onValueChange={(value) => setAge(value as AgeName | "now")}>
            <SelectTrigger aria-label="Age after posting" className="min-w-28">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="now">Now</SelectItem>
              {agesFor(performance.data?.media_type).map((value) => (
                <SelectItem key={value} value={value}>
                  At {AGE_LABEL[value]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div
          aria-busy={performance.isFetching || undefined}
          className={cn(performance.isPlaceholderData && "text-fg-secondary")}
        >
          {performance.isPending ? (
            <div className="grid grid-cols-2 gap-2" aria-label="Loading figures">
              {Array.from({ length: 6 }, (_, i) => (
                <Skeleton key={i} className="h-14 rounded-lg" />
              ))}
            </div>
          ) : performance.isError ? (
            <InlineError error={performance.error} onRetry={() => void performance.refetch()} />
          ) : (
            <Figures performance={performance.data} account={account} slug={slug} timeZone={timeZone} now={now} />
          )}
        </div>

        <div className="space-y-2 border-t border-line pt-4">
          <h3 className={ITEM_TITLE}>Compared with earlier posts</h3>
          <div
            className={cn(comparison.isPlaceholderData && "text-fg-secondary")}
            aria-busy={comparison.isFetching || undefined}
          >
            {comparison.isPending ? (
              <div className="space-y-2" aria-label="Loading the comparison">
                <Skeleton className="h-3 w-2/3" />
                <Skeleton className="h-3 w-full" />
                <Skeleton className="h-3 w-5/6" />
              </div>
            ) : comparison.isError ? (
              <InlineError error={comparison.error} onRetry={() => void comparison.refetch()} />
            ) : (
              <Comparison comparison={comparison.data} now={now} />
            )}
          </div>
        </div>
      </section>
    </Card>
  );
}
