"use client";

import type { Route } from "next";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { PageFrame } from "@/components/shell/PageFrame";
import { cn } from "@/lib/utils";
import { ErrorState } from "@/components/states/ErrorState";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { isNotFound } from "@/lib/api/errors";
import { NotFoundState } from "@/components/states/NotFoundState";
import { usePost, useSocialAccounts } from "@/lib/api/queries";
import { mediaTypeLabel } from "@/lib/comments/format";
import { formatDay } from "@/lib/tz";
import { useNow } from "@/lib/use-browser-state";
import { useCurrentWorkspace } from "@/lib/workspace";

import { CommentsColumn } from "./CommentsColumn";
import { PostInsightsTab } from "./PostInsightsTab";
import { PostPanel } from "./PostPanel";
import { PostPerformanceCard } from "./PostPerformanceCard";
import { PostSummaryCard } from "./PostSummaryCard";
import { TopicsCard } from "./TopicsCard";

/**
 * A 340 px left column from 1024 px; one column on phones and tablets (UX-SCR-05). The children run
 * post, comments, insights, so below 1024 px the comments follow the post (UI-056); from 1024 px the
 * post and the insights share the left column and the comments span both rows. From 1280 px the
 * insights (summary, topics, performance) take a right column, so the comments aren't stretched
 * across a wide screen, and both side columns stay put under the page header while the comments
 * scroll (owner, 2026-10-24). A side column taller than the screen scrolls on its own.
 */
const SIDE_STICKY =
  "xl:sticky xl:top-[calc(var(--banner-h,0px)+var(--page-header-h,0px)+1.5rem)] xl:max-h-[calc(100dvh-var(--banner-h,0px)-var(--page-header-h,0px)-3rem)] xl:self-start xl:overflow-y-auto";
export const DETAIL_GRID_CLASS =
  "grid gap-4 lg:grid-cols-[340px_minmax(0,1fr)] lg:grid-rows-[auto_1fr] lg:items-start lg:gap-6 xl:grid-cols-[300px_minmax(0,1fr)_340px] xl:grid-rows-1";

function DetailSkeleton() {
  return (
    <div role="status" className="w-full p-4 md:p-6" aria-busy="true" aria-label="Loading the post">
      <Skeleton className="mb-6 h-8 w-56" />
      <div className={DETAIL_GRID_CLASS}>
        <div className="space-y-4">
          <Skeleton className="aspect-square w-full rounded-xl" />
          <Skeleton className="h-28 w-full rounded-xl" />
        </div>
        <Card className="space-y-3">
          {Array.from({ length: 5 }, (_, i) => (
            <div key={i} className="flex gap-3">
              <Skeleton className="size-8 rounded-full" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-3 w-1/3" />
                <Skeleton className="h-3 w-2/3" />
              </div>
            </div>
          ))}
        </Card>
      </div>
    </div>
  );
}

/**
 * UX-SCR-05 / FR-CMT-04 / FR-ANL-02: a post's comments page. Left: the post, its counts and
 * sentiment, the summary, topics and performance at an age compared with earlier posts. Main: the
 * filter chips and comment rows with their actions. post.updated and comment.* keep it live.
 * C-234: a second tab holds everything the platform says about the post; `?tab=insights` opens it.
 */
export function PostDetailPage({ postId }: { postId: string }) {
  const workspace = useCurrentWorkspace();
  const now = useNow();
  const post = usePost(workspace.id, postId);
  const accounts = useSocialAccounts(workspace.id);
  const [tab, setTab] = useState(useSearchParams()?.get("tab") === "insights" ? "insights" : "comments");
  const changeTab = (next: string) => {
    setTab(next);
    // The address follows without a navigation, so a link or a reload opens the same tab.
    window.history.replaceState(null, "", next === "insights" ? "?tab=insights" : window.location.pathname);
  };
  const back = {
    href: `/w/${workspace.slug}/comments` as Route,
    label: "Comments",
  };

  if (post.isPending) return <DetailSkeleton />;
  if (post.isError) {
    if (isNotFound(post.error)) return <NotFoundState thing="post" backHref={back.href} backLabel="Back to Comments" />;
    return <ErrorState error={post.error} onRetry={() => void post.refetch()} />;
  }

  const data = post.data;
  const account = accounts.data?.find((item) => item.id === data.social_account_id);
  // formatDay capitalises Today and Yesterday for labels on their own; mid-sentence they're lower case.
  const day = formatDay(data.posted_at, workspace.timezone, now);
  const title = `${mediaTypeLabel(data.media_type, data.permalink)} from ${/^(Today|Yesterday|Tomorrow)$/.test(day) ? day.toLowerCase() : day}`;

  return (
    <Tabs value={tab} onValueChange={changeTab} className="block">
      <PageFrame
        title={title}
        back={back}
        actions={
          <TabsList aria-label="Post">
            <TabsTrigger value="comments">Comments</TabsTrigger>
            <TabsTrigger value="insights">Insights</TabsTrigger>
          </TabsList>
        }
      >
        {/* Stays mounted, so a reply being written isn't lost when looking at the insights. */}
        <TabsContent value="comments" forceMount className="data-[state=inactive]:hidden">
          <div className={DETAIL_GRID_CLASS} data-testid="post-detail">
            <div className={cn("min-w-0", SIDE_STICKY)} data-testid="post-side">
              <PostPanel post={data} account={account} slug={workspace.slug} timeZone={workspace.timezone} now={now} />
            </div>
            <div className="min-w-0 lg:col-start-2 lg:row-span-2 lg:row-start-1 xl:row-span-1">
              <CommentsColumn post={data} now={now} accountUsername={account?.username} platform={account?.platform}
                canPrivateReply={account ? account.capabilities.includes("private_reply") : undefined}
              />
            </div>
            <div className={cn("min-w-0 space-y-4 xl:col-start-3 xl:row-start-1", SIDE_STICKY)} data-testid="post-insights">
              <PostSummaryCard post={data} now={now} />
              <TopicsCard topics={data.topics} analysed={data.stats.analysed} />
              <PostPerformanceCard
                wid={workspace.id}
                postId={data.id}
                account={account}
                slug={workspace.slug}
                timeZone={workspace.timezone}
                now={now}
              />
            </div>
          </div>
        </TabsContent>
        <TabsContent value="insights">
          <PostInsightsTab post={data} account={account} slug={workspace.slug} timeZone={workspace.timezone} now={now} wid={workspace.id} />
        </TabsContent>
      </PageFrame>
    </Tabs>
  );
}
