"use client";

import { AlertTriangle, ArrowDown, ArrowUp, Bookmark, Clock, Heart, type LucideIcon, MessageCircle, Send } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { type ReactNode, useId, useState } from "react";

import { BarChart } from "@/components/charts/BarChart";
import { LineChart } from "@/components/charts/LineChart";
import { ErrorState } from "@/components/states/ErrorState";
import { ChartSkeleton, MetricTileSkeleton } from "@/components/states/skeletons";
import { Alert, AlertAction, AlertDescription } from "@/components/ui/alert";
import { Card, CardDescription, CardHeader, CardInset, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { AGE_LABEL, formatDuration, formatWatchTime } from "@/lib/analytics/format";
import {
  BREAKDOWN_TAB,
  BREAKDOWN_TITLE,
  ENGAGEMENT_BREAKDOWNS,
  formatPercent,
  PEOPLE_BREAKDOWNS,
  platformName,
  RATE_HINT,
  RATE_LABEL,
  rateVerdict,
  rowLabel,
  SOURCE_BREAKDOWNS,
  statusNote,
  VIEWING_BREAKDOWNS,
} from "@/lib/analytics/insights";
import { usePostInsights } from "@/lib/api/queries";
import type { InsightBreakdown, PostDetail, PostInsights, SocialAccount } from "@/lib/api/types";
import { formatCount, formatPlural, mediaTypeLabel } from "@/lib/comments/format";
import { formatDayTime } from "@/lib/tz";
import { cn } from "@/lib/utils";
import { KPI } from "@/styles/tokens";

import { PostThumb } from "./PostThumb";

type Tile = { label: string; value: string; note?: string };

function tile(label: string, value: number | null | undefined, format: (n: number) => string = formatCount, note?: string): Tile[] {
  return value === null || value === undefined ? [] : [{ label, value: format(value), note }];
}

function Section({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <Card asChild>
      <section aria-labelledby={id} className="space-y-4">
        <CardHeader>
          <CardTitle id={id}>{title}</CardTitle>
          {note ? <CardDescription>{note}</CardDescription> : null}
        </CardHeader>
        {children}
      </section>
    </Card>
  );
}

/** By how many figures lead: they always fill the row, so none is left on a line of its own. */
const LEAD_COLUMNS = ["", "", "grid-cols-2", "grid-cols-2 sm:grid-cols-3 max-sm:[&>*:last-child]:col-span-2", "grid-cols-2 lg:grid-cols-4"];

/** The first four figures lead; the rest follow, smaller, in the same columns. */
function Tiles({ tiles }: { tiles: Tile[] }) {
  const lead = tiles.slice(0, 4);
  const rest = tiles.slice(4);
  return (
    <div className="space-y-4">
      <dl className={cn("grid gap-2", LEAD_COLUMNS[lead.length])}>
        {lead.map((item) => (
          <CardInset key={item.label} padding="compact">
            <dt className="text-xs text-fg-secondary">{item.label}</dt>
            <dd className={KPI}>{item.value}</dd>
            {item.note ? <dd className="text-xs text-fg-secondary">{item.note}</dd> : null}
          </CardInset>
        ))}
      </dl>
      {rest.length ? (
        <dl className="grid grid-cols-2 gap-x-2 gap-y-4 lg:grid-cols-4">
          {rest.map((item) => (
            <div key={item.label} className="px-3">
              <dt className="text-xs text-fg-secondary">{item.label}</dt>
              <dd className="text-base font-semibold tabular-nums">{item.value}</dd>
              {item.note ? <dd className="text-xs text-fg-secondary">{item.note}</dd> : null}
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}

/** Bars in one colour: the length is the figure and the name beside it says which row it is. */
function BreakdownBars({ breakdown, platform }: { breakdown: InsightBreakdown; platform?: string | null }) {
  return (
    <BarChart
      label={BREAKDOWN_TITLE[breakdown.name]}
      currentLabel={breakdown.unit === "percent" ? "Share" : "Count"}
      format={breakdown.unit === "percent" ? formatPercent : formatCount}
      fixedTop={breakdown.unit === "percent" ? 100 : undefined}
      rows={breakdown.rows.map((row) => {
        const name = rowLabel(breakdown.name, row.key, platform);
        return { key: row.key, label: <bdi title={name}>{name}</bdi>, name, color: 0, value: row.value };
      })}
    />
  );
}

function BreakdownSections({ insights, names, platform }: { insights: PostInsights; names: InsightBreakdown["name"][]; platform?: string | null }) {
  return names.flatMap((name) => {
    const found = insights.breakdowns.find((b) => b.name === name && b.of === "post");
    return found
      ? [
          <Section key={name} title={BREAKDOWN_TITLE[name]}>
            <BreakdownBars breakdown={found} platform={platform} />
          </Section>,
        ]
      : [];
  });
}

/** One card for breakdowns that answer the same question, one shown at a time. */
function BreakdownGroup({ insights, names, platform }: { insights: PostInsights; names: InsightBreakdown["name"][]; platform?: string | null }) {
  const [picked, setPicked] = useState<string | null>(null);
  const found = names.flatMap((name) => insights.breakdowns.find((b) => b.name === name && b.of === "post") ?? []);
  const shown = found.find((b) => b.name === picked) ?? found[0];
  if (!shown) return null;
  return (
    <Section title={BREAKDOWN_TITLE[shown.name]}>
      <Chips label="Show" value={shown.name} options={found.map(({ name }) => ({ value: name, label: BREAKDOWN_TAB[name] ?? BREAKDOWN_TITLE[name] }))} onChange={setPicked} />
      <BreakdownBars breakdown={shown} platform={platform} />
    </Section>
  );
}

function ViewsOverTime({ insights, plural }: { insights: PostInsights; plural: string }) {
  const points = insights.views_over_time;
  const typical = points.some((p) => p.typical != null);
  if (points.filter((p) => p.views != null).length + (typical ? 1 : 0) < 2) return null;
  return (
    <Section
      title="Views over time"
      note={
        typical
          ? `Total views since posting, against the middle of your last ${insights.typical_posts} ${plural}.`
          : `Total views since posting. Your typical post shows once 3 earlier ${plural} have been read at the same age.`
      }
    >
      <LineChart
        label="Views over time"
        xName="Time after posting"
        beforeLabel={null}
        height={260}
        format={(n) => formatCount(Math.round(n))}
        points={points.map((p) => ({
          key: p.age,
          label: p.age === "now" ? "Now" : AGE_LABEL[p.age],
          title: p.age === "now" ? "Now" : `${AGE_LABEL[p.age]} after posting`,
        }))}
        series={[
          { key: "views", label: "This post", color: 0, values: points.map((p) => p.views) },
          ...(typical ? [{ key: "typical", label: "Your typical post", color: 0, reference: true, values: points.map((p) => p.typical) }] : []),
        ]}
      />
    </Section>
  );
}

function Rates({ insights, plural }: { insights: PostInsights; plural: string }) {
  if (insights.rates.length === 0) return null;
  const age = insights.rates_age === "lifetime" ? "Latest figures" : `At ${AGE_LABEL[insights.rates_age]} after posting`;
  const compared = insights.rates.some((r) => r.typical != null);
  return (
    <Section title="What affects your views" note={compared ? `${age}, against your earlier ${plural} at the same age.` : `${age}.`}>
      <dl className="divide-y divide-line-subtle">
        {insights.rates.map((item) => {
          const verdict = rateVerdict(item);
          const Icon = verdict?.word === "Higher" ? ArrowUp : ArrowDown;
          return (
            <div key={item.rate} className="flex items-center justify-between gap-4 py-2.5 first:pt-0 last:pb-0" data-rate={item.rate}>
              <dt className="min-w-0 text-sm">
                {RATE_LABEL[item.rate]}
                <span className="block text-xs text-fg-secondary">{RATE_HINT[item.rate]}</span>
              </dt>
              <dd className="shrink-0 text-right">
                <span className="block text-base font-semibold tabular-nums">{formatPercent(item.value)}</span>
                {verdict && item.typical != null ? (
                  <span
                    className={cn(
                      "flex items-center justify-end gap-1 text-xs",
                      verdict.good === null ? "text-fg-secondary" : verdict.good ? "text-success" : "text-danger-fg",
                    )}
                  >
                    {verdict.good === null ? null : <Icon className="size-3" aria-hidden />}
                    {verdict.word === "Same" ? "About typical" : `${verdict.word} than typical`} ({formatPercent(item.typical)})
                  </span>
                ) : null}
              </dd>
            </div>
          );
        })}
      </dl>
    </Section>
  );
}

function Retention({ insights, seconds, platform }: { insights: PostInsights; seconds: number | null; platform?: string | null }) {
  const { retention, retention_rank: rank } = insights;
  if (retention.length < 2) return null;
  const through = (index: number) => Math.round((index / (retention.length - 1)) * 100);
  return (
    <Section
      title="How long people watched"
      note={`${seconds != null ? `${formatDuration(seconds)} on average. ` : ""}The share of plays still watching at each moment${platform === "youtube" ? "; replays can take it past 100%" : ""}.`}
    >
      <LineChart
        label="How long people watched"
        xName="Part of the video"
        beforeLabel={null}
        height={180}
        format={formatPercent}
        points={retention.map((_, index) => ({ key: String(index), label: `${through(index)}%`, title: `${through(index)}% of the way through` }))}
        series={[{ key: "watching", label: "Still watching", color: 0, values: retention }]}
      />
      {rank != null ? (
        <p className="text-xs text-fg-secondary">
          Compared with YouTube videos of a similar length, it holds viewers {rank >= 55 ? "better than average" : rank <= 45 ? "less than average" : "about as well as average"} ({Math.round(rank)} out of 100, where 50 is the middle).
        </p>
      ) : null}
    </Section>
  );
}

const dayLabel = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

function ByDay({ insights, title, note, keys }: { insights: PostInsights; title: string; note: string; keys: { key: "views" | "likes" | "comments" | "shares" | "follows"; label: string }[] }) {
  const { days } = insights;
  const shown = keys.filter(({ key }) => days.some((day) => (day[key] ?? 0) > 0));
  if (days.length < 2 || shown.length === 0) return null;
  return (
    <Section title={title} note={note}>
      <LineChart
        label={title}
        xName="Day"
        beforeLabel="Day before"
        height={180}
        format={formatCount}
        points={days.map((day) => ({ key: day.day, label: dayLabel.format(new Date(`${day.day}T00:00:00Z`)) }))}
        series={shown.map(({ key, label }) => ({ key, label, color: keys.findIndex((k) => k.key === key), values: days.map((day) => day[key]) }))}
      />
    </Section>
  );
}

const GROUPS = [
  { of: "post", label: "Viewers" },
  { of: "followers", label: "Followers" },
  { of: "reached", label: "Reached this month" },
  { of: "engaged", label: "Engaged this month" },
] as const;

function Chips({ label, value, options, onChange }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (value: string) => void }) {
  if (options.length < 2) return null;
  return (
    <ToggleGroup type="single" variant="chips" aria-label={label} value={value} onValueChange={(next) => next && onChange(next)} className="flex-wrap">
      {options.map((option) => (
        <ToggleGroupItem key={option.value} value={option.value}>
          {option.label}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

/** Who watched: one group of people and one dimension at a time, like the platforms' own page. */
function People({ insights, platform }: { insights: PostInsights; platform?: string | null }) {
  const [of, setOf] = useState<string | null>(null);
  const [name, setName] = useState<string | null>(null);
  const people = insights.breakdowns.filter((b) => PEOPLE_BREAKDOWNS.includes(b.name));
  const groups = GROUPS.filter((g) => people.some((b) => b.of === g.of));
  if (groups.length === 0) return null;
  const group = groups.find((g) => g.of === of) ?? groups[0];
  const names = PEOPLE_BREAKDOWNS.filter((n) => people.some((b) => b.of === group.of && b.name === n));
  const shown = names.find((n) => n === name) ?? names[0];
  const whole = group.of !== "post";
  return (
    <Section
      title={whole ? "Your account's audience" : "Who watched"}
      note={
        whole
          ? `${platformName(platform)} doesn't say who watched one post, so this is your whole account.`
          : platform === "facebook"
            ? "Shares of the time people spent watching."
            : undefined
      }
    >
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Chips label="People" value={group.of} options={groups.map((g) => ({ value: g.of, label: g.label }))} onChange={setOf} />
        <Chips label="Split by" value={shown} options={names.map((n) => ({ value: n, label: BREAKDOWN_TITLE[n] }))} onChange={setName} />
      </div>
      <BreakdownBars breakdown={people.find((b) => b.of === group.of && b.name === shown)!} platform={platform} />
    </Section>
  );
}

const COUNTS: { key: "likes" | "comments" | "shares" | "saves"; label: string; Icon: LucideIcon }[] = [
  { key: "likes", label: "Likes", Icon: Heart },
  { key: "comments", label: "Comments", Icon: MessageCircle },
  { key: "shares", label: "Shares", Icon: Send },
  { key: "saves", label: "Saves", Icon: Bookmark },
];

/** The post the figures are about, with the tabs that split them. */
function PostStrip({ post, insights, timeZone, now }: { post: PostDetail; insights: PostInsights; timeZone: string; now: Date }) {
  const { metrics, captured_at: read } = insights.performance;
  return (
    <Card className="flex flex-wrap items-center gap-4">
      <PostThumb post={post} className="size-16 shrink-0 rounded-lg" />
      <div className="min-w-0 flex-1 basis-48 space-y-1">
        <p className="truncate text-sm font-medium">{post.caption || mediaTypeLabel(post.media_type, post.permalink)}</p>
        <p className="text-xs text-fg-secondary">
          Posted {formatDayTime(post.posted_at, timeZone, now)}
          {read ? ` · Updated ${formatDayTime(read, timeZone, now)}` : null}
        </p>
        <ul aria-label="Interactions" className="flex flex-wrap gap-x-4 gap-y-1">
          {COUNTS.filter(({ key }) => metrics[key] != null).map(({ key, label, Icon }) => (
            <li key={key} className="flex items-center gap-1 text-xs font-semibold tabular-nums">
              <Icon className="size-3.5 text-fg-secondary" aria-hidden />
              <span className="sr-only">{label}: </span>
              {formatCount(metrics[key] as number)}
            </li>
          ))}
        </ul>
      </div>
      <TabsList aria-label="Insights" className="w-full lg:w-auto">
        <TabsTrigger value="overview">Overview</TabsTrigger>
        <TabsTrigger value="engagement">Engagement</TabsTrigger>
        <TabsTrigger value="audience">Audience</TabsTrigger>
      </TabsList>
    </Card>
  );
}

const PANEL = "flex flex-col gap-4";
// Cards in a row share one height. What a platform doesn't give is left out, so a card left on its
// own takes the whole row and a row with none is not there.
const PAIRS = "grid gap-4 empty:hidden lg:grid-cols-2 lg:[&>*:last-child:nth-child(odd)]:col-span-2";
const THIRDS = "grid gap-4 empty:hidden xl:grid-cols-3 xl:[&>*:only-child]:col-span-3";
const WIDE_FIRST = `${THIRDS} xl:[&>*:first-child:not(:only-child)]:col-span-2`;
const WIDE_LAST = `${THIRDS} xl:[&>*:last-child:not(:only-child)]:col-span-2`;

/**
 * C-234: everything the platform says about one post, laid out like its own insights page:
 * Overview, Engagement and Audience. A part the platform doesn't give is left out, never shown
 * as 0 or estimated.
 */
export function PostInsightsTab({
  wid,
  post,
  account,
  slug,
  timeZone,
  now,
}: {
  wid: string;
  post: PostDetail;
  account: SocialAccount | undefined;
  slug: string;
  timeZone: string;
  now: Date;
}) {
  const query = usePostInsights(wid, post.id);
  if (query.isPending) {
    return (
      <div role="status" aria-busy="true" aria-label="Loading the insights" className="space-y-4">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => (
            <MetricTileSkeleton key={i} />
          ))}
        </div>
        <ChartSkeleton />
      </div>
    );
  }
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  const insights = query.data;
  const platform = account?.platform;
  const youtube = platform === "youtube";
  const { metrics, extra_metrics: extra } = insights.performance;
  const totals = insights.totals;
  const plural = youtube ? "videos" : formatPlural(post.media_type);
  const seconds = totals.avg_view_seconds ?? extra?.avg_view_seconds ?? null;
  const follows = totals.follows ?? extra?.follows;
  const note = statusNote(insights.status, platform);

  const summary = [
    ...tile("Views", metrics.views),
    ...tile("Viewers", metrics.reach),
    ...tile("Average watch time", seconds, formatDuration),
    ...tile("Engagement rate", metrics.engagement_rate, formatPercent),
    ...tile("Average percent viewed", extra?.avg_view_percent, formatPercent),
    ...tile("Watch time", totals.watch_minutes ?? extra?.watch_minutes, formatWatchTime),
    ...tile(youtube ? "Subscribers gained" : "Follows", follows),
    ...tile("Engaged views", totals.engaged_views, formatCount, "Watched past the start"),
    ...tile("Views on Facebook", totals.facebook_views),
    ...tile("Plays", totals.first_plays, formatCount, "Without replays"),
    ...tile("Replays", totals.replays),
    ...tile("Organic views", totals.organic_views),
    ...tile("Views from ads", totals.paid_views || null),
  ];
  const interactions = [
    ...tile("Likes", metrics.likes),
    ...tile("Comments", metrics.comments),
    ...tile("Shares", metrics.shares),
    ...tile("Saves", metrics.saves),
    ...tile("Dislikes", totals.dislikes),
    ...tile("Added to playlists", totals.playlist_adds),
    ...tile(youtube ? "Subscribers gained" : "Follows", follows),
    ...tile("Subscribers lost", totals.unfollows),
    ...tile("Replies", extra?.replies),
    ...tile("Clicks", extra?.clicks),
    ...tile("Taps forward", extra?.taps_forward),
    ...tile("Taps back", extra?.taps_back),
    ...tile("Swipes forward", extra?.swipes_forward),
    ...tile("Exits", extra?.exits),
  ];
  const followers = insights.breakdowns.find((b) => b.name === "followers");
  const hasPeople = Boolean(followers) || insights.breakdowns.some((b) => PEOPLE_BREAKDOWNS.includes(b.name));

  return (
    <Tabs defaultValue="overview" className="gap-4" data-testid="post-insights-tab">
      <PostStrip post={post} insights={insights} timeZone={timeZone} now={now} />
      {note ? (
        <Alert
          tone={insights.status === "too_early" ? "brand" : "warning"}
          icon={insights.status === "too_early" ? <Clock /> : <AlertTriangle />}
          action={
            insights.status === "permission" ? (
              <AlertAction asChild>
                <Link href={`/w/${slug}/connections` as Route}>Reconnect</Link>
              </AlertAction>
            ) : insights.status === "unavailable" ? (
              <AlertAction onClick={() => void query.refetch()}>Try again</AlertAction>
            ) : undefined
          }
        >
          <AlertDescription>{note}</AlertDescription>
        </Alert>
      ) : null}
      <TabsContent value="overview" className={PANEL}>
        <Section title="Summary">
          {summary.length ? <Tiles tiles={summary} /> : <p className="text-sm text-fg-secondary">No figures yet. Amplychat reads the first ones 1 h after posting.</p>}
        </Section>
        <div className={WIDE_FIRST}>
          <ViewsOverTime insights={insights} plural={plural} />
          <Rates insights={insights} plural={plural} />
        </div>
        <div className={PAIRS}>
          <Retention insights={insights} seconds={seconds} platform={platform} />
          <ByDay insights={insights} title="Views each day" note="YouTube counts days in Pacific time and is about two days behind." keys={[{ key: "views", label: "Views" }]} />
          <BreakdownGroup insights={insights} names={SOURCE_BREAKDOWNS} platform={platform} />
          <BreakdownGroup insights={insights} names={VIEWING_BREAKDOWNS} platform={platform} />
        </div>
      </TabsContent>
      <TabsContent value="engagement" className={PANEL}>
        <Section title="Interactions">
          {interactions.length ? <Tiles tiles={interactions} /> : <p className="text-sm text-fg-secondary">No interactions yet.</p>}
        </Section>
        <div className={PAIRS}>
          <ByDay
            insights={insights}
            title="Interactions each day"
            note="When people liked, commented and shared."
            keys={[
              { key: "likes", label: "Likes" },
              { key: "comments", label: "Comments" },
              { key: "shares", label: "Shares" },
            ]}
          />
          <BreakdownSections insights={insights} names={ENGAGEMENT_BREAKDOWNS} platform={platform} />
        </div>
      </TabsContent>
      <TabsContent value="audience" className={PANEL}>
        <div className={WIDE_LAST}>
          {followers ? (
            <Section title={youtube ? "Subscribers and others" : BREAKDOWN_TITLE.followers} note="Shares of this post's views.">
              <BreakdownBars breakdown={followers} platform={platform} />
            </Section>
          ) : null}
          <People insights={insights} platform={platform} />
        </div>
        {hasPeople || note ? null : (
          <Section title="Audience">
            <p className="max-w-[65ch] text-sm text-fg-secondary">
              {platformName(platform)} hasn&apos;t given audience figures for this post. It needs enough viewers first, usually 100.
            </p>
          </Section>
        )}
      </TabsContent>
    </Tabs>
  );
}
