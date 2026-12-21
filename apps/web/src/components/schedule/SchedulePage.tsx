"use client";

import { PAGE_TITLE } from "@/styles/tokens";
import { ChevronLeft, ChevronRight, ListFilter, PanelRight, Plus } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { PLATFORM_LOGO_BG, PlatformGlyph } from "@/components/connections/PlatformGlyph";
import { EmptyState } from "@/components/states/EmptyState";
import { ErrorState } from "@/components/states/ErrorState";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { TOAST_ACTION_DURATION } from "@/components/ui/sonner";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { useSocialAccounts } from "@/lib/api/queries";
import {
  useCalendar,
  useCreateScheduledPost,
  useDeleteScheduledPost,
  useDuplicateScheduledPost,
  useQueuePost,
  useReschedulePost,
  useSchedulePost,
  useScheduledPostList,
  useUnschedulePost,
} from "@/lib/api/queries/calendar";
import type { ScheduledPostSummary, ScheduledPostView } from "@/lib/api/types";
import { accountLabel } from "@/lib/automations/accounts";
import { isPlanLimitError } from "@/lib/api/errors";
import { minWidth } from "@/lib/breakpoints";
import { emptyStates } from "@/lib/copy";
import { PLATFORM_LABEL } from "@/lib/inbox/format";
import { toastError } from "@/lib/toast-error";
import {
  CALENDAR_VIEWS,
  instantAt,
  rangeFor,
  rangeLabel,
  shiftAnchor,
  shortDay,
  todayKey,
  TOO_SOON_MESSAGE,
  tooSoon,
  withTimeOf,
  zoneLabel,
  type CalendarView,
} from "@/lib/schedule/dates";
import {
  captionLine,
  firstProblem,
  instagramAccountColors,
  lockedMessage,
  moveErrorMessage,
  needsComposer,
  POST_STATUS,
  STATUS_GROUPS,
} from "@/lib/schedule/format";
import { publishingAccounts } from "@/lib/publishing/rules";
import { formatDayTime } from "@/lib/tz";
import { useMediaQuery, useNow, useStoredString } from "@/lib/use-browser-state";
import { STICKY_PAGE_HEADER } from "@/components/shell/PageFrame";
import { cn } from "@/lib/utils";
import { useCurrentWorkspace } from "@/lib/workspace";

import { AgendaView } from "./AgendaView";
import { CalendarDndProvider, type DragSource, type DropTarget } from "./calendar-dnd";
import { HashtagGroupsDialog } from "./HashtagGroupsDialog";
import { ListView } from "./ListView";
import { MonthView } from "./MonthView";
import { MoveToDialog, type MoveRequest } from "./MoveToDialog";
import { AccountAvatar } from "./post-parts";
import { PostingTimesDrawer } from "./PostingTimesDrawer";
import { ScheduleProvider, type PostActions, type ScheduleContextValue } from "./schedule-context";
import { ScheduleRail } from "./ScheduleRail";
import { WeekView } from "./WeekView";

const VIEW_KEY = "socialhood:schedule-view";
const VIEW_LABEL: Record<CalendarView, string> = { month: "Month", week: "Week", list: "List" };
const ALL_GROUPS = new Set<ScheduledPostView>(STATUS_GROUPS.map((g) => g.value));

/** UX-SCR-04 / FR-PUB-08: the Schedule page. Owners and admins only (§2.15). */
export function SchedulePage({ now }: { now?: Date } = {}) {
  const workspace = useCurrentWorkspace();
  if (workspace.role === "agent") {
    return (
      <EmptyState
        className="flex-1"
        title="Schedule is for owners and admins"
        body="Ask an owner or admin of this workspace to plan posts."
        action={
          <Link href={`/w/${workspace.slug}/home` as Route} className="text-sm text-brand-fg underline-offset-4 hover:underline">
            Go to Home
          </Link>
        }
      />
    );
  }
  return <ScheduleScreen fixedNow={now} />;
}

function ScheduleScreen({ fixedNow }: { fixedNow?: Date }) {
  const workspace = useCurrentWorkspace();
  const wid = workspace.id;
  const router = useRouter();
  const liveNow = useNow();
  const now = fixedNow ?? liveNow;
  const clock = useCallback(() => fixedNow ?? new Date(), [fixedNow]);

  // Server values: phone-first. A week grid squeezed onto a phone, or the 250 px rail inline beside
  // it, would flash before the agenda; on a desktop the agenda and the "Drafts and queue" button
  // show for a moment instead. (The page mounts after the workspace loads, in the browser, so
  // today these are fallbacks.)
  const phone = !useMediaQuery(minWidth("md"), false);
  const wide = useMediaQuery(minWidth("wide"), false);

  // ---- view and range (UX-SCR-04: the view is remembered per browser)
  const [storedView, setView] = useStoredString<CalendarView>(VIEW_KEY, "week");
  const view: CalendarView = (CALENDAR_VIEWS as readonly string[]).includes(storedView) ? (storedView as CalendarView) : "week";
  const [anchor, setAnchor] = useState(() => todayKey(now, workspace.timezone));
  const [listTab, setListTab] = useState<ScheduledPostView>("scheduled");
  const range = rangeFor(view === "month" ? "month" : "week", anchor);

  // ---- data
  const allAccounts = useSocialAccounts(wid);
  const features = workspace.features;
  const accounts = useMemo(() => publishingAccounts(allAccounts.data ?? [], features ?? []), [allAccounts.data, features]);
  // Read in the List view too: the right rail's figures come from it.
  const calendar = useCalendar(wid, range.from, range.to);
  const drafts = useScheduledPostList(wid, "drafts");
  const timeZone = calendar.data?.timezone ?? workspace.timezone;

  // ---- filters (FR-PUB-08: accounts and status; the Messages layer)
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const [groups, setGroups] = useState<Set<ScheduledPostView>>(() => new Set(ALL_GROUPS));
  const [showMessages, setShowMessages] = useState(true);
  const [showSlots, setShowSlots] = useState(true);

  const posts = useMemo(
    () =>
      (calendar.data?.posts ?? []).filter(
        (post) =>
          groups.has(POST_STATUS[post.status].group) &&
          (post.targets.length === 0 || post.targets.some((t) => !hidden.has(t.social_account_id))),
      ),
    [calendar.data, groups, hidden],
  );
  const messages = useMemo(
    () => (showMessages ? (calendar.data?.messages ?? []).filter((m) => !hidden.has(m.social_account_id)) : []),
    [calendar.data, showMessages, hidden],
  );
  const slots = useMemo(
    () => (showSlots ? (calendar.data?.slots ?? []).filter((s) => !hidden.has(s.social_account_id)) : []),
    [calendar.data, showSlots, hidden],
  );
  const listAccounts = hidden.size > 0 ? accounts.filter((a) => !hidden.has(a.id)).map((a) => a.id) : null;

  // ---- dialogs
  const [railOpen, setRailOpen] = useState(false);
  const [postingOpen, setPostingOpen] = useState(false);
  const [hashtagsOpen, setHashtagsOpen] = useState(false);
  // Move to… stays mounted and keeps its last request while it closes (its exit plays).
  const [moveRequest, setMoveRequest] = useState<MoveRequest | null>(null);
  const [moveOpen, setMoveOpen] = useState(false);
  const openMove = (request: MoveRequest) => {
    setMoveRequest(request);
    setMoveOpen(true);
  };
  // Like Move to…, the delete confirmation keeps its request while it closes, so its text stays
  // through the exit and focus can go back to the menu that opened it.
  const [deleteRequest, setDeleteRequest] = useState<MoveRequest | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const deleted = useRef(false);

  // ---- mutations
  const create = useCreateScheduledPost(wid);
  const reschedule = useReschedulePost(wid);
  const scheduleDraft = useSchedulePost(wid);
  const queue = useQueuePost(wid);
  const unschedule = useUnschedulePost(wid);
  const duplicate = useDuplicateScheduledPost(wid);
  const remove = useDeleteScheduledPost(wid);

  const composerHref = useCallback(
    (post: Pick<ScheduledPostSummary, "id">) => `/w/${workspace.slug}/schedule/${post.id}` as Route,
    [workspace.slug],
  );
  const openComposer = useCallback(
    (post: Pick<ScheduledPostSummary, "id">, query = "") => router.push(`${composerHref(post)}${query}` as Route),
    [composerHref, router],
  );
  const say = (message: string) => setAnnouncement(message);

  /** A move or schedule the API accepted; a refusal puts the card back (F-13 "Calendar moves"). */
  const move = (post: ScheduledPostSummary, at: Date): Promise<string | null> => {
    const when = formatDayTime(at, timeZone, now);
    if (post.status === "draft") {
      return scheduleDraft
        .mutateAsync({ post, publishAt: at.toISOString() })
        .then(() => {
          toast.success(`Scheduled for ${when}`);
          say(`${captionLine(post.caption)} scheduled for ${when}.`);
          return null;
        })
        .catch((error: unknown) => {
          // Over the plan's scheduled posts (402): the card goes back and the upgrade dialog says why.
          if (isPlanLimitError(error)) return null;
          if (!needsComposer(error)) return moveErrorMessage(error);
          // Not ready: the composer opens with its failing checklist items (F-13).
          toast.error("Finish this post to schedule it. The checklist shows what's missing.");
          openComposer(post);
          return null;
        });
    }
    return reschedule
      .mutateAsync({ post, publishAt: at.toISOString() })
      .then(() => {
        toast.success(`Moved to ${when}`);
        say(`${captionLine(post.caption)} moved to ${when}.`);
        return null;
      })
      .catch((error: unknown) => (isPlanLimitError(error) ? null : moveErrorMessage(error)));
  };

  /** Where a drop lands: the target time, or the post's own time on another day (Month). */
  const dropTime = (post: ScheduledPostSummary, target: DropTarget): Date | null => {
    if (target.minutes !== null) return instantAt(target.day, target.minutes, timeZone);
    return post.publish_at ? withTimeOf(target.day, post.publish_at, timeZone) : null;
  };

  const onDrop = (source: DragSource, target: DropTarget) => {
    const { post } = source;
    const at = dropTime(post, target);
    if (!at) {
      openMove({ post, day: target.day });
      return;
    }
    if (post.publish_at && new Date(post.publish_at).getTime() === at.getTime() && post.status === "scheduled") return;
    if (tooSoon(at, clock())) {
      toast.error(TOO_SOON_MESSAGE);
      say(`Not moved. ${TOO_SOON_MESSAGE}`);
      return;
    }
    void move(post, at).then((problem) => {
      if (problem) {
        toast.error(problem);
        say(`Not moved. ${problem}`);
      }
    });
  };

  const describeDrag = (source: DragSource, target: DropTarget | null) => {
    if (!target) return { text: `${captionLine(source.post.caption)}: drop on the calendar`, ok: true };
    const at = dropTime(source.post, target);
    if (!at) return { text: `${shortDay(target.day)}: pick a time next`, ok: true };
    if (tooSoon(at, clock())) return { text: TOO_SOON_MESSAGE, ok: false };
    return { text: formatDayTime(at, timeZone, now), ok: true };
  };

  const onLocked = (post: ScheduledPostSummary) => {
    toast.error(lockedMessage(post));
    say(lockedMessage(post));
  };

  const newPost = (at: Date | null) => {
    if (create.isPending) return;
    create.mutate(
      { publishAt: at ? at.toISOString() : null },
      {
        onSuccess: (post) => openComposer(post),
        onError: (error) => toastError(error),
      },
    );
  };

  const actions: PostActions = {
    moveTo: (post, returnFocus, day) => openMove({ post, returnFocus, day }),
    queue: (post) =>
      queue.mutate(post, {
        onSuccess: (saved) => {
          const when = saved.publish_at ? formatDayTime(saved.publish_at, timeZone, now) : "the next free time";
          toast.success(`Added to the queue for ${when}`);
          say(`${captionLine(post.caption)} added to the queue for ${when}.`);
        },
        onError: (error) => {
          if (needsComposer(error, ["publish_at", "targets"])) {
            toast.error("Finish this post to schedule it. The checklist shows what's missing.");
            openComposer(post);
          } else toastError(error, firstProblem(error));
        },
      }),
    unschedule: (post) =>
      unschedule.mutate(post, {
        onSuccess: () => toast.success("Moved to drafts. It keeps its time."),
        onError: (error) => toast.error(moveErrorMessage(error)),
      }),
    duplicate: (post) =>
      duplicate.mutate(post, {
        onSuccess: (copy) =>
          toast.success("Duplicated as a draft", {
            action: { label: "Open", onClick: () => openComposer(copy) },
            duration: TOAST_ACTION_DURATION,
          }),
        onError: (error) => toastError(error),
      }),
    remove: (post, returnFocus) => {
      setDeleteRequest({ post, returnFocus });
      setDeleteOpen(true);
    },
    newPostAt: (at) => newPost(at),
  };

  const busyIds = new Set<string>(
    [
      reschedule.isPending ? reschedule.variables?.post.id : undefined,
      scheduleDraft.isPending ? scheduleDraft.variables?.post.id : undefined,
      queue.isPending ? queue.variables?.id : undefined,
      unschedule.isPending ? unschedule.variables?.id : undefined,
      remove.isPending ? remove.variables?.id : undefined,
    ].filter((id): id is string => Boolean(id)),
  );

  const context: ScheduleContextValue = {
    wid,
    slug: workspace.slug,
    timeZone,
    now,
    accounts: new Map((allAccounts.data ?? []).map((a) => [a.id, a])),
    // The same identities the post composer gives these accounts.
    colors: instagramAccountColors(allAccounts.data ?? []),
    actions,
    composerHref,
    busyIds,
  };

  const today = todayKey(now, timeZone);
  const unit = view === "month" ? "month" : "week";
  const hiddenCount = ALL_GROUPS.size - groups.size + (showMessages ? 0 : 1) + (showSlots ? 0 : 1);
  const draftCount = drafts.data?.pages[0]?.items.length ?? 0;
  const emptyRange =
    calendar.isSuccess && calendar.data.posts.length === 0 && drafts.isSuccess && draftCount === 0;

  const rail = (inline: boolean) => (
    <ScheduleRail
      calendar={calendar.data}
      drafts={drafts}
      accounts={accounts}
      dragEnabled={inline && !phone}
      onEditPostingTimes={() => {
        setRailOpen(false);
        setPostingOpen(true);
      }}
      onHashtagGroups={() => {
        setRailOpen(false);
        setHashtagsOpen(true);
      }}
      onShowAllDrafts={() => {
        setRailOpen(false);
        setListTab("drafts");
        setView("list");
      }}
    />
  );

  let main;
  if (view === "list") {
    main = <ListView accountIds={listAccounts} tab={listTab} onTabChange={setListTab} />;
  } else if (calendar.isPending) {
    main = <CalendarSkeleton />;
  } else if (calendar.isError && !calendar.data) {
    main = <ErrorState error={calendar.error} onRetry={() => void calendar.refetch()} />;
  } else if (phone) {
    main = <AgendaView days={range.days} posts={posts} messages={messages} quietWhenEmpty={emptyRange} />;
  } else if (view === "month") {
    main = (
      <MonthView
        anchor={anchor}
        days={range.days}
        posts={posts}
        messages={messages}
        onOpenWeek={(day) => {
          setAnchor(day);
          setView("week");
        }}
      />
    );
  } else {
    main = <WeekView days={range.days} posts={posts} messages={messages} slots={slots} />;
  }
  // The week and month grids scroll inside the frame, and the rail beside them scrolls on its own,
  // so the page is the shell's full-height frame (RG-14; Month too since C-230: a long rail used to
  // scroll the whole page, toolbar included). The list scrolls with the page.
  const fillsHeight = view !== "list" && !phone;

  return (
    <ScheduleProvider value={context}>
      <CalendarDndProvider enabled={!phone} onDrop={onDrop} onLocked={onLocked} describe={describeDrag}>
        <div
          className={cn("w-full p-4 pt-0 md:p-6 md:pt-0", fillsHeight && "flex min-h-0 flex-1 flex-col")}
          data-shell-fill={fillsHeight ? "" : undefined}
        >
          <header className={cn(STICKY_PAGE_HEADER, "mb-4 flex flex-wrap items-start justify-between gap-3 pt-4")}>
            <div>
              <h1 ref={heading} tabIndex={-1} className={cn(PAGE_TITLE, "outline-none")}>
                Schedule
              </h1>
              <p className="text-xs text-fg-secondary">Times in {zoneLabel(timeZone)}</p>
            </div>
            {/* The only primary on the page: the empty states below point at it. The queue is a choice in
                the composer's When section (UI-054: the header's "Add to queue" was removed). */}
            <Button onClick={() => newPost(null)} loading={create.isPending}>
              <Plus aria-hidden /> New post
            </Button>
          </header>

          <div className="mb-3 flex flex-wrap items-center gap-2">
            <ToggleGroup value={view} onValueChange={(value) => setView(value as CalendarView)} aria-label="View" size="sm" className="w-auto">
              {CALENDAR_VIEWS.map((value) => (
                <ToggleGroupItem key={value} value={value}>
                  {VIEW_LABEL[value]}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>

            {view !== "list" ? (
              <div className="flex items-center gap-1">
                <Button variant="ghost" size="icon" aria-label={`Previous ${unit}`} onClick={() => setAnchor(shiftAnchor(view, anchor, -1))}>
                  <ChevronLeft aria-hidden />
                </Button>
                <span className="min-w-28 text-center text-sm font-medium tabular-nums" aria-live="polite">
                  {rangeLabel(view, anchor, today)}
                </span>
                <Button variant="ghost" size="icon" aria-label={`Next ${unit}`} onClick={() => setAnchor(shiftAnchor(view, anchor, 1))}>
                  <ChevronRight aria-hidden />
                </Button>
                <Button variant="secondary" size="sm" onClick={() => setAnchor(today)}>
                  Today
                </Button>
              </div>
            ) : null}

            {accounts.length > 1 ? (
              <div role="group" aria-label="Accounts" className="flex items-center gap-1">
                {accounts.map((account) => {
                  const shown = !hidden.has(account.id);
                  return (
                    // A toggle around the account's avatar: 32 px, 40 px on coarse pointers.
                    <Tooltip key={account.id}>
                      <TooltipTrigger asChild>
                        <button
                          type="button"
                          aria-pressed={shown}
                          aria-label={accountLabel(account)}
                          onClick={() =>
                            setHidden((current) => {
                              const next = new Set(current);
                              if (shown) next.add(account.id);
                              else next.delete(account.id);
                              return next;
                            })
                          }
                          className={cn(
                            "grid size-8 place-items-center rounded-full transition-[opacity,filter,background-color] duration-fast ease-standard hover:bg-hover pointer-coarse:size-10",
                            !shown && "opacity-40 grayscale",
                          )}
                        >
                          <AccountAvatar account={account} accountId={account.id} />
                        </button>
                      </TooltipTrigger>
                      {/* The platform's mark beside the name (owner, 2026-12-22): two accounts can share a handle. */}
                      <TooltipContent>
                        <span
                          role="img"
                          aria-label={PLATFORM_LABEL[account.platform]}
                          className={cn("grid size-4 shrink-0 place-items-center rounded-sm text-on-brand", PLATFORM_LOGO_BG[account.platform])}
                        >
                          <PlatformGlyph platform={account.platform} className="size-2.5" />
                        </span>
                        {accountLabel(account)}
                      </TooltipContent>
                    </Tooltip>
                  );
                })}
              </div>
            ) : null}

            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="secondary" size="sm">
                  <ListFilter aria-hidden />
                  {hiddenCount > 0 ? `Show (${hiddenCount} hidden)` : "Show"}
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start">
                <DropdownMenuLabel>Posts</DropdownMenuLabel>
                {STATUS_GROUPS.map((group) => (
                  <DropdownMenuCheckboxItem
                    key={group.value}
                    checked={groups.has(group.value)}
                    onSelect={(event) => event.preventDefault()}
                    onCheckedChange={(checked) =>
                      setGroups((current) => {
                        const next = new Set(current);
                        if (checked) next.add(group.value);
                        else next.delete(group.value);
                        return next;
                      })
                    }
                  >
                    {group.label}
                  </DropdownMenuCheckboxItem>
                ))}
                <DropdownMenuSeparator />
                <DropdownMenuLabel>Layers</DropdownMenuLabel>
                <DropdownMenuCheckboxItem
                  checked={showMessages}
                  onSelect={(event) => event.preventDefault()}
                  onCheckedChange={(checked) => setShowMessages(checked === true)}
                >
                  Scheduled DMs
                </DropdownMenuCheckboxItem>
                <DropdownMenuCheckboxItem
                  checked={showSlots}
                  onSelect={(event) => event.preventDefault()}
                  onCheckedChange={(checked) => setShowSlots(checked === true)}
                >
                  Free queue times
                </DropdownMenuCheckboxItem>
              </DropdownMenuContent>
            </DropdownMenu>

            {!wide ? (
              <Button variant="secondary" size="sm" className="ml-auto" onClick={() => setRailOpen(true)}>
                <PanelRight aria-hidden /> Drafts and queue
              </Button>
            ) : null}
          </div>

          {emptyRange && view !== "list" ? (
            <Card className="mb-3">
              <EmptyState
                size="compact"
                {...emptyStates.schedule}
              />
            </Card>
          ) : null}

          <div className={cn("flex gap-4", fillsHeight && "min-h-0 flex-1")}>
            <div className={cn("min-w-0 flex-1", fillsHeight && "flex min-h-0 flex-col")}>{main}</div>
            {wide ? (
              <aside aria-label="Drafts and queue" className={cn("w-[250px] shrink-0", fillsHeight && "min-h-0 overflow-y-auto")}>
                {rail(true)}
              </aside>
            ) : null}
          </div>
        </div>

        {!wide ? (
          <Sheet open={railOpen} onOpenChange={setRailOpen}>
            <SheetContent side="right" className="gap-0 overflow-y-auto">
              <SheetHeader>
                <SheetTitle>Drafts and queue</SheetTitle>
                <SheetDescription>Schedule a draft from its menu, or add it to the queue.</SheetDescription>
              </SheetHeader>
              <div className="px-4 pb-4">{rail(false)}</div>
            </SheetContent>
          </Sheet>
        ) : null}

        <PostingTimesDrawer open={postingOpen} onOpenChange={setPostingOpen} accounts={accounts} />
        <HashtagGroupsDialog open={hashtagsOpen} onOpenChange={setHashtagsOpen} />

        <MoveToDialog
          open={moveOpen}
          request={moveRequest}
          timeZone={timeZone}
          now={clock()}
          onClose={() => setMoveOpen(false)}
          onMove={async (at) => {
            if (!moveRequest) return null;
            const problem = await move(moveRequest.post, at);
            if (!problem) setMoveOpen(false);
            return problem;
          }}
        />

        <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
          <AlertDialogContent
            onCloseAutoFocus={(event) => {
              // Back to the menu button that asked (UX-A11Y-02); the request outlives the close.
              if (deleteRequest?.returnFocus?.isConnected) {
                event.preventDefault();
                deleteRequest.returnFocus.focus();
              } else if (deleted.current) {
                // The post, and the menu button that asked, are gone: land on the page heading.
                event.preventDefault();
                heading.current?.focus();
              }
              deleted.current = false;
            }}
          >
            <AlertDialogHeader>
              <AlertDialogTitle>Delete this post?</AlertDialogTitle>
              <AlertDialogDescription>{deleteRequest ? deleteDescription(deleteRequest.post) : null}</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Keep post</AlertDialogCancel>
              <AlertDialogAction
                variant="destructive"
                onClick={() => {
                  const post = deleteRequest?.post;
                  if (!post) return;
                  remove.mutate(post, {
                    onSuccess: () => {
                      deleted.current = true;
                      toast.success("Post deleted");
                    },
                    onError: (error) => toast.error(moveErrorMessage(error)),
                  });
                }}
              >
                Delete post
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>

        <p role="status" aria-live="polite" className="sr-only">
          {announcement}
        </p>
      </CalendarDndProvider>
    </ScheduleProvider>
  );
}

function deleteDescription(post: ScheduledPostSummary): string {
  switch (post.status) {
    case "scheduled":
      return `"${captionLine(post.caption)}" won't be published.`;
    case "published":
    case "partially_published":
      return "It stays on Instagram and in Comments.";
    case "failed":
    case "canceled":
      return "It won't be retried.";
    default:
      return `The draft "${captionLine(post.caption)}" is removed.`;
  }
}

function CalendarSkeleton() {
  return (
    <Card role="status" className="space-y-2" aria-busy="true" aria-label="Loading the calendar">
      <Skeleton className="h-6 w-full" />
      {Array.from({ length: 6 }, (_, i) => (
        <Skeleton key={i} className="h-16 w-full" />
      ))}
    </Card>
  );
}
