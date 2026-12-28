"use client";

import { AlertTriangle } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { EmptyState } from "@/components/states/EmptyState";
import { ErrorState } from "@/components/states/ErrorState";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBleed, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { useAgentHandoff, type CommentReplyHandoff } from "@/lib/agent/handoff";
import { ApiError, isNotFound } from "@/lib/api/errors";
import { useFetchPostComments, usePostComments } from "@/lib/api/queries";
import type { CommentFilter, Platform, PostDetail } from "@/lib/api/types";
import { flattenComments } from "@/lib/comments/cache";
import { COMMENT_FILTERS, filterEmpty, formatCount, isAnalysing } from "@/lib/comments/format";
import { useCurrentWorkspace } from "@/lib/workspace";

import { CommentRow } from "./CommentRow";

function RowSkeletons() {
  return (
    <ul aria-busy="true" aria-label="Loading comments">
      {Array.from({ length: 5 }, (_, i) => (
        <li key={i} className="flex gap-3 border-b border-line-subtle px-(--card-padding) py-3 last:border-b-0">
          <Skeleton className="size-8 rounded-full" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-3 w-1/3" />
            <Skeleton className="h-3 w-2/3" />
          </div>
        </li>
      ))}
    </ul>
  );
}

/**
 * UX-SCR-05 main column: the filter chips (All, Needs reply, Positive, Neutral, Negative, Questions, Buying
 * signals, Spam, Hidden) and the comment rows, newest first. comment.created and comment.updated
 * patch the loaded lists (F-12).
 */
export function CommentsColumn({
  post,
  now,
  accountUsername,
  platform,
  canPrivateReply,
}: {
  post: PostDetail;
  now: Date;
  accountUsername?: string | null;
  platform?: Platform;
  canPrivateReply?: boolean;
}) {
  const workspace = useCurrentWorkspace();
  // The card's "n need a reply" opens the post with this chip chosen (?filter=needs_reply).
  const requested = useSearchParams()?.get("filter");
  const [filter, setFilter] = useState<CommentFilter>(requested === "needs_reply" ? "needs_reply" : "all");
  const comments = usePostComments(workspace.id, post.id, filter);
  const items = flattenComments(comments.data);
  const fetched = useFetchPostComments(workspace.id, post.id);
  // Where focus goes when a confirmed delete removes the row it was on.
  const headingRef = useRef<HTMLHeadingElement>(null);
  const canDelete = workspace.role === "owner" || workspace.role === "admin";

  // FR-AGT-03: a reply Ask Amplychat prepared for a comment on this post opens in that
  // comment's composer. It is taken once; the comment is looked for in the first few pages.
  const handoff = useAgentHandoff((state) => (state.commentReply?.post_id === post.id ? state.commentReply : null));
  const takeCommentReply = useAgentHandoff((state) => state.takeCommentReply);
  const [prepared, setPrepared] = useState<CommentReplyHandoff | null>(null);
  if (handoff && handoff.nonce !== prepared?.nonce) {
    setPrepared(handoff);
    setFilter("all");
  }
  useEffect(() => {
    if (handoff) takeCommentReply(handoff.nonce);
  }, [handoff, takeCommentReply]);
  const target = prepared ? items.find((comment) => comment.id === prepared.comment_id) : undefined;
  const pagesLoaded = comments.data?.pages.length ?? 0;
  const searching = Boolean(prepared && !target && comments.hasNextPage && pagesLoaded < PREPARED_SEARCH_PAGES);
  const { fetchNextPage, isFetchingNextPage } = comments;
  useEffect(() => {
    if (searching && !isFetchingNextPage) void fetchNextPage();
  }, [searching, isFetchingNextPage, fetchNextPage]);
  // Older comments load as the reader nears the end. After an error only the button asks again.
  const moreRef = useRef<HTMLDivElement>(null);
  const loadMore = comments.hasNextPage && !comments.isFetching && !comments.isFetchNextPageError;
  useEffect(() => {
    if (!loadMore || !moreRef.current || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(([entry]) => entry?.isIntersecting && void fetchNextPage(), {
      rootMargin: "300px",
    });
    observer.observe(moreRef.current);
    return () => observer.disconnect();
  }, [loadMore, fetchNextPage]);
  const missing = Boolean(prepared && !target && !searching && comments.isSuccess && filter === "all");

  let content;
  if (comments.isPending) content = <RowSkeletons />;
  else if (comments.isError && !comments.data) content = <ErrorState error={comments.error} onRetry={() => void comments.refetch()} />;
  else if (items.length === 0) {
    content = (
      <div className="p-(--card-padding)">
        <EmptyState
          size="compact"
          {...filterEmpty(filter, isAnalysing(post.stats))}
          action={
            filter === "all" ? undefined : (
              <Button variant="secondary" size="sm" onClick={() => setFilter("all")}>
                Show all
              </Button>
            )
          }
        />
      </div>
    );
  } else {
    content = (
      <>
        <ul aria-label="Comments" data-testid="comment-list">
          {items.map((comment) => {
            const isTarget = prepared?.comment_id === comment.id;
            return (
              <CommentRow
                key={isTarget ? `${comment.id}:${prepared.nonce}` : comment.id}
                comment={comment}
                wid={workspace.id}
                slug={workspace.slug}
                timeZone={workspace.timezone}
                now={now}
                canDelete={canDelete}
                onRemoved={() => headingRef.current?.focus()}
                accountUsername={accountUsername}
                platform={platform}
                canPrivateReply={canPrivateReply}
                prepared={isTarget ? { kind: prepared.private ? "dm" : "reply", text: prepared.text } : undefined}
              />
            );
          })}
        </ul>
        {comments.hasNextPage ? (
          <div ref={moreRef} className="flex justify-center border-t border-line-subtle p-3">
            <Button
              variant="secondary"
              onClick={() => void comments.fetchNextPage()}
              disabled={comments.isFetchingNextPage}
            >
              {comments.isFetchingNextPage ? "Loading…" : "Show more comments"}
            </Button>
          </div>
        ) : null}
      </>
    );
  }

  return (
    <Card asChild>
      <section aria-labelledby="post-comments-heading">
        {/* The heading and the filters stay in view under the page's sticky header while the
            comments scroll (owner, 2026-10-24). They bleed to the card's edges and top, on the
            work-pane glass, so the comments blur beneath them. */}
        <div className="bg-panel sticky top-[calc(3.5rem+var(--page-header-h,0px))] z-10 -mx-(--card-padding) -mt-(--card-padding) rounded-t-xl border-b border-line px-(--card-padding) pt-(--card-padding) pb-3 md:top-[calc(var(--banner-h,0px)+var(--page-header-h,0px))]">
          <CardTitle id="post-comments-heading" ref={headingRef} tabIndex={-1} className="mb-3">
            Comments
          </CardTitle>
          <p role="status" className="mb-3 text-xs text-fg-secondary empty:hidden">
            {fetched.isPending
              ? "Checking for new comments…"
              : fetched.isError
                ? fetched.error instanceof ApiError && fetched.error.code === "account_needs_reconnect"
                  ? "This account isn't connected, so new comments can't be fetched. Reconnect it in Connections."
                  : isNotFound(fetched.error)
                    ? "This video was deleted on YouTube, so it no longer shows in Posts. These are its saved comments."
                    : "Couldn't check for new comments. These are the saved ones; refresh the page to try again."
                : null}
          </p>
          <ToggleGroup
            variant="chips"
            aria-label="Filter comments"
            value={filter}
            onValueChange={(value) => setFilter(value as CommentFilter)}
            data-testid="comment-filters"
          >
            {COMMENT_FILTERS.map((option) => (
              <ToggleGroupItem key={option.value} value={option.value}>
                {option.label}
                {option.value === "important" && (post.stats.important ?? 0) > 0 ? (
                  <span className="ml-1 tabular-nums" data-testid="important-chip-count">
                    {formatCount(post.stats.important ?? 0)}
                  </span>
                ) : null}
                {option.value === "needs_reply" && (post.needs_reply_count ?? 0) > 0 ? (
                  <span className="ml-1 tabular-nums" data-testid="needs-reply-chip-count">
                    {formatCount(post.needs_reply_count ?? 0)}
                  </span>
                ) : null}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </div>
        {missing && prepared ? (
          <Alert tone="warning" icon={<AlertTriangle />} className="mt-4" data-testid="prepared-missing">
            <AlertDescription>
              <p>
                The comment Ask Amplychat prepared a reply for isn&apos;t among this post&apos;s latest comments. It
                may have been deleted.
              </p>
              <p className="mt-1 break-words whitespace-pre-wrap text-fg-secondary">{prepared.text}</p>
            </AlertDescription>
          </Alert>
        ) : null}
        <CardBleed className="mt-4">{content}</CardBleed>
      </section>
    </Card>
  );
}

/** How many pages of comments to look through for a prepared reply's comment. */
const PREPARED_SEARCH_PAGES = 5;
