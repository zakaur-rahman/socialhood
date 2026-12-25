"use client";

import {
  CalendarClock,
  Clapperboard,
  Copy,
  EllipsisVertical,
  ExternalLink,
  GalleryHorizontal,
  ImageOff,
  ListPlus,
  MessageSquare,
  Pencil,
  Trash2,
  Undo2,
} from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useRef, useState, type PointerEvent as ReactPointerEvent } from "react";

import { PLATFORM_LOGO_RING } from "@/components/connections/PlatformGlyph";
import { YouTubeGlyph } from "@/components/connections/YouTubeGlyph";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { usePost } from "@/lib/api/queries";
import type { ScheduledPostSummary, SocialAccount } from "@/lib/api/types";
import { formatCount } from "@/lib/automations/format";
import { plural } from "@/lib/copy";
import { initial } from "@/lib/inbox/format";
import { captionLine, POST_STATUS, UNKNOWN_ACCOUNT_COLOR, youtubeStatus } from "@/lib/schedule/format";
import { IDENTITY_FILL } from "@/lib/ui/identity";
import { cn } from "@/lib/utils";

import { accountColor, useSchedule } from "./schedule-context";

const THUMB_SIZE = { 24: "size-6 rounded-sm", 40: "size-10 rounded-md", 48: "size-12 rounded-lg" } as const;

/**
 * The ring says which platform the account is on (owner, 2026-12-22, C-230): with more accounts
 * than identities, identity rings repeated and told nothing. Neutral for an account the page
 * doesn't know, or a disconnected one.
 */
function platformRing(account: SocialAccount | undefined): string {
  return account && account.status !== "disconnected" ? PLATFORM_LOGO_RING[account.platform] : UNKNOWN_ACCOUNT_COLOR.ring;
}

/**
 * The post's first image in its first account's platform ring (UX-SCR-04, C-230), or a calm
 * placeholder by format when there is no media yet.
 */
export function PostThumbnail({
  post,
  size,
  className,
}: {
  post: Pick<ScheduledPostSummary, "thumbnail_url" | "format" | "targets">;
  size: keyof typeof THUMB_SIZE;
  className?: string;
}) {
  const schedule = useSchedule();
  const [failed, setFailed] = useState(false);
  const ring = platformRing(schedule.accounts.get(post.targets[0]?.social_account_id ?? ""));
  // A video uploaded straight to YouTube has no thumbnail of ours: YouTube's mark stands in.
  const youtube = isYouTubePost(post, schedule.accounts);
  const Icon = post.format === "reel" ? Clapperboard : post.format === "carousel" ? GalleryHorizontal : ImageOff;
  return (
    <span
      className={cn(
        "relative grid shrink-0 place-items-center overflow-hidden bg-field ring-2 ring-offset-1 ring-offset-panel",
        THUMB_SIZE[size],
        ring,
        className,
      )}
    >
      {post.thumbnail_url && !failed ? (
        // eslint-disable-next-line @next/next/no-img-element -- uploaded media of any size
        <img
          src={post.thumbnail_url}
          alt=""
          loading="lazy"
          draggable={false}
          onError={() => setFailed(true)}
          className="size-full object-cover"
        />
      ) : youtube ? (
        <YouTubeGlyph className={size === 24 ? "size-3 text-fg-secondary" : "size-4 text-fg-secondary"} />
      ) : (
        <Icon className={size === 24 ? "size-3 text-fg-secondary" : "size-4 text-fg-secondary"} aria-hidden />
      )}
    </span>
  );
}

/**
 * The account's picture in its platform's ring (C-230), or its initial on its identity's
 * gradient (lib/ui/identity, D-13). The initial is decorative: the name is beside the avatar, or
 * on the button or group that holds it.
 */
export function AccountAvatar({ account, accountId, size = 20 }: { account?: SocialAccount; accountId: string; size?: 20 | 28 | 36 }) {
  const schedule = useSchedule();
  const color = accountColor(schedule, accountId);
  const name = account?.username ?? account?.display_name ?? "Account";
  return (
    <Avatar
      className={cn(
        "ring-2 ring-offset-1 ring-offset-panel",
        platformRing(account),
        size === 20 ? "size-5" : size === 28 ? "size-7" : "size-9",
      )}
    >
      {account?.profile_picture_url ? <AvatarImage src={account.profile_picture_url} alt="" /> : null}
      <AvatarFallback
        aria-hidden
        className={cn(
          "font-semibold",
          color.gradient ? [IDENTITY_FILL, color.gradient] : "bg-raised text-fg",
          size === 36 ? "text-sm" : "text-2xs",
        )}
      >
        {/* A YouTube channel past the three identities shows YouTube's mark; its name is beside it. */}
        {account?.platform === "youtube" && !color.gradient ? <YouTubeGlyph className="size-3/5" /> : initial(name)}
      </AvatarFallback>
    </Avatar>
  );
}

/** The post goes to a YouTube channel. */
export function isYouTubePost(post: Pick<ScheduledPostSummary, "targets">, accounts: Map<string, SocialAccount>): boolean {
  return post.targets.some((t) => t.youtube || accounts.get(t.social_account_id)?.platform === "youtube");
}

/** C-195: YouTube's mark on a post for a YouTube channel, named for screen readers. Nothing for other posts. */
export function YouTubeMark({ post, className }: { post: Pick<ScheduledPostSummary, "targets">; className?: string }) {
  const schedule = useSchedule();
  if (!isYouTubePost(post, schedule.accounts)) return null;
  return (
    <span className={cn("inline-flex text-youtube", className)} role="img" aria-label="YouTube" data-testid="youtube-mark">
      <YouTubeGlyph className="size-3" />
    </span>
  );
}

/** The post's accounts, named for screen readers. */
export function TargetAvatars({ post }: { post: Pick<ScheduledPostSummary, "targets"> }) {
  const schedule = useSchedule();
  if (post.targets.length === 0) return <span className="text-xs text-fg-secondary">No account yet</span>;
  const names = post.targets
    .map((t) => schedule.accounts.get(t.social_account_id))
    .map((a) => (a?.username ? `@${a.username}` : (a?.display_name ?? "An account")))
    .join(", ");
  return (
    <span className="flex -space-x-1" role="img" aria-label={names}>
      {post.targets.map((target) => (
        <AccountAvatar
          key={target.social_account_id}
          accountId={target.social_account_id}
          account={schedule.accounts.get(target.social_account_id)}
        />
      ))}
    </span>
  );
}

/** GR-39: marks a Story in lists and on the calendar. Nothing for any other post. */
export function StoryBadge({ post, className }: { post: Pick<ScheduledPostSummary, "format">; className?: string }) {
  if (post.format !== "story") return null;
  return (
    <Badge size="md" className={className} data-testid="story-badge">
      Story
    </Badge>
  );
}

export function StatusChip({ post, className }: { post: Pick<ScheduledPostSummary, "status"> & { targets?: ScheduledPostSummary["targets"] }; className?: string }) {
  const status = POST_STATUS[post.status];
  return (
    <Badge tone={status.tone} size="md" className={className}>
      {(post.targets && youtubeStatus({ status: post.status, targets: post.targets })) ?? status.label}
    </Badge>
  );
}

/** The first published account's link on its platform. */
export function permalinkOf(post: Pick<ScheduledPostSummary, "targets">): string | null {
  const target = post.targets.find((t) => t.permalink || t.youtube?.url);
  return target ? (target.permalink ?? target.youtube?.url ?? null) : null;
}

/** "View on Facebook", "View on YouTube" or "View on Instagram": the platform of the account the link is from. */
export function viewLabelOf(post: Pick<ScheduledPostSummary, "targets">, accounts: Map<string, SocialAccount>): string {
  const target = post.targets.find((t) => t.permalink || t.youtube?.url);
  const platform = target ? accounts.get(target.social_account_id)?.platform : undefined;
  if (target?.youtube?.url || platform === "youtube") return "View on YouTube";
  return platform === "facebook" ? "View on Facebook" : "View on Instagram";
}

function mediaItemOf(post: Pick<ScheduledPostSummary, "targets">): string | null {
  return post.targets.find((t) => t.post_id)?.post_id ?? null;
}

/**
 * The calendar card's menu button (UI-032). With a fine pointer it is a 24 px ⋯ at the card's end
 * (WCAG 2.5.8's minimum; the card's link keeps the rest of the width). With a coarse pointer a
 * 40 px button doesn't fit beside the title of a 24 px month card (it squeezed the title to
 * nothing), so the button becomes the card: transparent, over the whole card, its glyph hidden so
 * the time and title get the full width. A tap anywhere on the card opens the menu, whose Edit or
 * Open item goes to the composer; the card shows pressed while it is open, and the focus outline
 * goes round the card. It never reaches past the card, so it covers no neighbour. Hover, focus and
 * pressed match Button's ghost.
 */
const CARD_TRIGGER =
  "mr-0.5 grid size-6 shrink-0 place-items-center rounded-md text-fg-secondary transition-[color,background-color] duration-fast ease-standard hover:bg-hover hover:text-fg aria-expanded:bg-pressed aria-expanded:text-fg focus-visible:-outline-offset-2 disabled:pointer-events-none disabled:opacity-50 pointer-coarse:absolute pointer-coarse:inset-0 pointer-coarse:mr-0 pointer-coarse:size-auto pointer-coarse:justify-items-end pointer-coarse:pr-1.5";

/**
 * The post's actions (UX-A11Y-02: always visible). "Move to…" is the keyboard and phone
 * alternative to dragging (FR-PUB-08). `card` is the calendar card's trigger (CARD_TRIGGER);
 * `sm` (the rail) and `lg` (rows) are Button's `icon-sm` and `icon`, 40 px on coarse pointers.
 */
export function PostMenu({
  post,
  className,
  size = "sm",
}: {
  post: ScheduledPostSummary;
  className?: string;
  size?: "card" | "sm" | "lg";
}) {
  const schedule = useSchedule();
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const touch = useRef(false);
  const { actions } = schedule;
  const busy = schedule.busyIds.has(post.id);
  const status = post.status;
  const permalink = permalinkOf(post);
  const mediaItem = mediaItemOf(post);
  const published = status === "published" || status === "partially_published";
  const label = captionLine(post.caption);
  const triggerProps = {
    ref: trigger,
    "aria-label": `Actions for ${label}`,
    disabled: busy,
    onPointerDown: (event: ReactPointerEvent<HTMLButtonElement>) => {
      // A press on the menu never starts a drag.
      event.stopPropagation();
      // Radix opens a menu on pointerdown. For touch that is the start of every swipe, so a
      // scroll that begins on a card would open its menu: touch opens it on the tap (click).
      touch.current = event.pointerType !== "mouse";
      if (touch.current) event.preventDefault();
    },
    onClick: () => {
      if (touch.current) setOpen((value) => !value);
      touch.current = false;
    },
  };
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        {size === "card" ? (
          <button type="button" className={cn(CARD_TRIGGER, className)} {...triggerProps}>
            <EllipsisVertical className="size-3" aria-hidden />
          </button>
        ) : (
          <Button
            variant="ghost"
            size={size === "sm" ? "icon-sm" : "icon"}
            className={cn("shrink-0 text-fg-secondary hover:text-fg", className)}
            {...triggerProps}
          >
            <EllipsisVertical aria-hidden />
          </Button>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem asChild>
          <Link href={schedule.composerHref(post)}>
            <Pencil aria-hidden />
            {status === "failed" || status === "canceled" ? "Edit and retry" : status === "draft" || status === "scheduled" || status === "pending_approval" ? "Edit" : "Open"}
          </Link>
        </DropdownMenuItem>
        {status === "scheduled" ? (
          <DropdownMenuItem onSelect={() => actions.moveTo(post, trigger.current)}>
            <CalendarClock aria-hidden /> Move to…
          </DropdownMenuItem>
        ) : null}
        {status === "draft" ? (
          <>
            <DropdownMenuItem onSelect={() => actions.moveTo(post, trigger.current)}>
              <CalendarClock aria-hidden /> Schedule for…
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => actions.queue(post)}>
              <ListPlus aria-hidden /> Add to queue
            </DropdownMenuItem>
          </>
        ) : null}
        {published && permalink ? (
          <DropdownMenuItem asChild>
            <a href={permalink} target="_blank" rel="noreferrer">
              <ExternalLink aria-hidden /> {viewLabelOf(post, schedule.accounts)}
            </a>
          </DropdownMenuItem>
        ) : null}
        {published && mediaItem ? (
          <DropdownMenuItem asChild>
            <Link href={`/w/${schedule.slug}/comments/${mediaItem}` as Route}>
              <MessageSquare aria-hidden /> Comments and results
            </Link>
          </DropdownMenuItem>
        ) : null}
        {status === "scheduled" || status === "pending_approval" ? (
          <DropdownMenuItem onSelect={() => actions.unschedule(post)}>
            <Undo2 aria-hidden /> Move to drafts
          </DropdownMenuItem>
        ) : null}
        <DropdownMenuItem onSelect={() => actions.duplicate(post)}>
          <Copy aria-hidden /> Duplicate
        </DropdownMenuItem>
        {status !== "publishing" ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem variant="destructive" onSelect={() => actions.remove(post, trigger.current)}>
              <Trash2 aria-hidden /> Delete
            </DropdownMenuItem>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** "Hovering a published card shows its link and first results" (UX-SCR-04). */
export function PublishedPeek({ post }: { post: ScheduledPostSummary }) {
  const schedule = useSchedule();
  const mediaItem = mediaItemOf(post);
  return (
    <span className="flex flex-col gap-0.5">
      <span className="font-medium">{captionLine(post.caption)}</span>
      {mediaItem ? <PeekResults wid={schedule.wid} postId={mediaItem} /> : <span>Results appear once the platform shares them.</span>}
      {permalinkOf(post) ? <span>{viewLabelOf(post, schedule.accounts)} from the post&apos;s menu.</span> : null}
    </span>
  );
}

function PeekResults({ wid, postId }: { wid: string; postId: string }) {
  const post = usePost(wid, postId);
  if (post.isPending) return <span>Loading results…</span>;
  if (post.isError) return <span>Results didn&apos;t load.</span>;
  const likes = post.data.like_count;
  const comments = post.data.comments_count;
  return (
    <span className="tabular-nums">
      {likes === null || likes === undefined ? "Likes hidden" : `${formatCount(likes)} ${plural(likes, "like", "likes")}`} · {formatCount(comments ?? 0)} {plural(comments ?? 0, "comment", "comments")}
    </span>
  );
}
