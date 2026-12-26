"use client";

import { ExternalLink, Pencil } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardInset } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import type { PostDetail, SocialAccount } from "@/lib/api/types";
import { PLATFORM_LABEL } from "@/lib/inbox/format";
import { accountLabel } from "@/lib/automations/accounts";
import { analysingText, formatCount, isAnalysing } from "@/lib/comments/format";
import { PERMISSION, useCan } from "@/lib/permissions";
import { formatDayTime } from "@/lib/tz";

import { EditPostDialog } from "./EditPostDialog";
import { PostThumb } from "./PostThumb";
import { SentimentBar, SentimentLegend } from "./SentimentBar";

const LONG_CAPTION = 220;

/** FR-CMT-02: "Analysing 12,400 of 58,000 comments" with a bar, instead of numbers that look final. */
export function AnalysisProgress({ analysed, total }: { analysed: number; total: number }) {
  return (
    <div className="space-y-1.5" data-testid="analysis-progress">
      <p role="status" className="text-xs text-fg-secondary">
        {analysingText({ analysed, total })}
      </p>
      <Progress aria-label="Comments analysed" value={analysed} max={total} />
    </div>
  );
}

/**
 * UX-SCR-05 left column, first card: the post, its caption and counts (Instagram's likes and
 * comments at the last sync), and the comment sentiment split with spam (FR-CMT-04).
 */
export function PostPanel({
  post,
  account,
  slug,
  timeZone,
  now,
}: {
  post: PostDetail;
  account: SocialAccount | undefined;
  slug: string;
  timeZone: string;
  now: Date;
}) {
  const [expanded, setExpanded] = useState(false);
  const caption = post.caption?.trim() ?? "";
  const long = caption.length > LONG_CAPTION;
  const { stats } = post;
  const { can } = useCan();
  const [editing, setEditing] = useState(false);
  const analysisOff = account?.ai_analysis_enabled === false;

  return (
    <Card asChild>
      <section aria-label="Post">
        <div className="flex gap-3 lg:flex-col">
          <PostThumb post={post} className="w-24 shrink-0 rounded-lg lg:w-full" />
          <div className="min-w-0 flex-1 space-y-2">
            {caption ? (
              <div>
                <p
                  className={
                    long && !expanded ? "line-clamp-4 text-sm whitespace-pre-line" : "text-sm whitespace-pre-line"
                  }
                >
                  {caption}
                </p>
                {long ? (
                  <Button
                    variant="link"
                    size="xs"
                    // In line with the caption: no side padding.
                    className="mt-1 px-0"
                    onClick={() => setExpanded((value) => !value)}
                    aria-expanded={expanded}
                  >
                    {expanded ? "Less" : "More"}
                  </Button>
                ) : null}
              </div>
            ) : (
              <p className="text-sm text-fg-secondary">No caption</p>
            )}
            <p className="text-xs text-fg-secondary">
              {account ? `${accountLabel(account)} · ` : ""}
              <time dateTime={post.posted_at}>{formatDayTime(post.posted_at, timeZone, now)}</time>
            </p>
            {post.permalink ? (
              <a
                href={post.permalink}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-xs text-brand-fg hover:underline pointer-coarse:min-h-10"
              >
                Open in {account ? PLATFORM_LABEL[account.platform] : "Instagram"} <ExternalLink className="size-3" aria-hidden />
              </a>
            ) : null}
            {post.editable && account && can(PERMISSION.managePublishing) ? (
              <div>
                <Button variant="secondary" size="sm" onClick={() => setEditing(true)}>
                  <Pencil aria-hidden /> Edit
                </Button>
                <EditPostDialog open={editing} onOpenChange={setEditing} postId={post.id} platform={account.platform} />
              </div>
            ) : null}
          </div>
        </div>

        {/* Below 1024 px the two counts are one line, so the comments stay near the top (UI-056). */}
        <dl className="mt-3 flex gap-4 text-sm lg:mt-4 lg:grid lg:grid-cols-2 lg:gap-2">
          <CardInset padding="compact" className="flex items-baseline gap-1.5 max-lg:border-0 max-lg:p-0 lg:block">
            <dt className="text-xs text-fg-secondary">Likes</dt>
            <dd className="font-semibold tabular-nums">
              {post.like_count == null ? "—" : formatCount(post.like_count)}
            </dd>
          </CardInset>
          <CardInset padding="compact" className="flex items-baseline gap-1.5 max-lg:border-0 max-lg:p-0 lg:block">
            <dt className="text-xs text-fg-secondary">Comments</dt>
            <dd className="font-semibold tabular-nums">{formatCount(stats.total)}</dd>
          </CardInset>
        </dl>

        <div className="mt-4 space-y-2" aria-label="Comment sentiment" role="group">
          {analysisOff ? (
            <p className="text-xs text-fg-secondary">
              AI analysis is off for {account ? accountLabel(account) : "this account"}, so new comments aren&apos;t
              analysed.{" "}
              <Link href={`/w/${slug}/connections` as Route} className="text-brand-fg hover:underline">
                Turn it on
              </Link>
            </p>
          ) : isAnalysing(stats) ? (
            <AnalysisProgress analysed={stats.analysed} total={stats.total} />
          ) : null}
          <SentimentBar positive={stats.positive} neutral={stats.neutral} negative={stats.negative} />
          <SentimentLegend
            positive={stats.positive}
            neutral={stats.neutral}
            negative={stats.negative}
            spam={stats.spam}
          />
        </div>
      </section>
    </Card>
  );
}
