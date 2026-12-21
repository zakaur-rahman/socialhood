"use client";

import {
  ChevronLeft,
  ChevronRight,
  MessageSquareText,
  ShieldCheck,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useMemo, useState } from "react";
import { toast } from "sonner";

import { SettingsCard } from "@/components/settings/SettingsCard";
import { SettingsFrame, SettingsPageHeader } from "@/components/settings/SettingsPageHeader";
import { EmptyState } from "@/components/states/EmptyState";
import { ErrorState } from "@/components/states/ErrorState";
import { Button } from "@/components/ui/button";
import { SearchInput } from "@/components/ui/search-input";
import { Badge } from "@/components/ui/badge";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { creditsText, MODE_LABEL } from "@/lib/agent/format";
import { askHref } from "@/lib/agent/routes";
import {
  useAgentPolicy,
  useAgentRun,
  useAgentRunHistory,
  useBilling,
  usageMeter,
  useUpdateAgentPolicy,
} from "@/lib/api/queries";
import type { AgentPermissions, AgentPolicy, AgentRun, AgentRunStatus } from "@/lib/api/types";
import { shortDate } from "@/lib/copy";
import { relativeTime } from "@/lib/time";
import { toastError } from "@/lib/toast-error";
import { formatDayTime } from "@/lib/tz";
import { useNow } from "@/lib/use-browser-state";
import { useCurrentWorkspace } from "@/lib/workspace";
import { EYEBROW } from "@/styles/tokens";

import { RunStatusChip, RunTrace, RunTraceSkeleton } from "./RunTrace";
import { useReturnFocus } from "./use-return-focus";

/** Each write capability of the agent policy (schemas/agent.py AgentPermissions), in words. */
const CAPABILITIES: Record<keyof AgentPermissions, string> = {
  send_replies: "send replies",
  schedule_messages: "schedule messages",
  schedule_posts: "schedule posts",
  create_automations: "create automations",
  delete_automations: "delete automations",
  bulk_actions: "change many items at once",
};

/** D-08: what the assistant may do, in one sentence (the six permission tiles it replaces). */
export function capabilitySentence(mode: string, permissions: AgentPermissions): string {
  if (mode === "copilot") {
    return "Ask Amplychat reads your workspace to answer. It can also schedule, publish and cancel posts, create automations and switch them on or off, add knowledge and import media. Every change waits for a member's approval first.";
  }
  const on = (Object.keys(CAPABILITIES) as (keyof AgentPermissions)[]).filter((key) => permissions[key]);
  if (mode === "read_only" || on.length === 0) {
    return "Ask Amplychat reads your posts, comments, conversations, automations and knowledge to answer. It can prepare a message, reply or automation for someone to finish, but it doesn't send, schedule or change anything itself.";
  }
  const list = on.map((key) => CAPABILITIES[key]);
  const joined = list.length > 1 ? `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}` : list[0];
  return `Ask Amplychat reads your workspace to answer and may ${joined}, following the member's role. Everything else it prepares for someone to finish.`;
}

/**
 * The run history's chips (C-066) as run statuses: Answered is a full or partial answer, Action
 * needed a run waiting for someone's approval (R2), Failed a run that failed or expired. All
 * also lists runs still working and cancelled ones.
 */
export const RUN_FILTERS: readonly { value: string; label: string; statuses: readonly AgentRunStatus[] }[] = [
  { value: "all", label: "All", statuses: [] },
  { value: "answered", label: "Answered", statuses: ["succeeded", "partial"] },
  { value: "action", label: "Action needed", statuses: ["awaiting_approval"] },
  { value: "failed", label: "Failed", statuses: ["failed", "expired"] },
];

/**
 * Settings → Agent (agent-architecture.html §12, C-066): what Ask Amplychat may do (C-231: read
 * only, or read and write with every change approved first) and the run history, where owners and
 * admins search, filter and open any run's trace (FR-AGT-07).
 */
export function AgentSettingsPage() {
  const workspace = useCurrentWorkspace();
  if (workspace.role === "agent") {
    return (
      <EmptyState
        className="flex-1"
        title="Run history is for owners and admins"
        body="Your own questions and answers are in Ask Amplychat."
        action={
          <Link href={askHref(workspace.slug)} className="text-sm text-brand-fg underline-offset-4 hover:underline">
            Open Ask Amplychat
          </Link>
        }
      />
    );
  }
  return (
    <SettingsFrame
      header={
        <SettingsPageHeader
          title="Ask Amplychat"
          description="What the assistant may do in this workspace, and every question it has answered: its steps, tools, results and credits."
          actions={<CreditsStat />}
        />
      }
    >
      <PolicyCard />
      <RunHistory />
    </SettingsFrame>
  );
}

/** This period's AI credits, which every run uses (GET …/billing). Nothing until it loads. */
function CreditsStat() {
  const workspace = useCurrentWorkspace();
  const billing = useBilling(workspace.id);
  const credits = usageMeter(billing.data, "ai_credits");
  // The box's place is held while the plan loads, so the header doesn't grow when it arrives.
  if (billing.isPending) return <Skeleton className="h-[4.25rem] w-36 rounded-lg" />;
  if (!credits || typeof credits.limit !== "number") return null;
  const count = new Intl.NumberFormat("en-US");
  return (
    <div className="rounded-lg bg-field px-4 py-2.5 text-right">
      <p className={EYEBROW}>AI credits</p>
      <p className="text-sm tabular-nums">
        <span className="text-lg font-semibold text-brand-fg">{count.format(credits.used)}</span>
        <span className="text-fg-secondary"> / {count.format(credits.limit)}</span>
      </p>
      {credits.period_end ? (
        <p className="text-xs text-fg-secondary">Resets on {shortDate(credits.period_end)}</p>
      ) : null}
    </div>
  );
}

function PolicyCard() {
  const workspace = useCurrentWorkspace();
  const policy = useAgentPolicy(workspace.id);
  const update = useUpdateAgentPolicy(workspace.id);
  const hintId = useId();
  const mode = policy.data?.mode;
  return (
    <SettingsCard
      id="agent-mode"
      icon={<ShieldCheck />}
      title="Capabilities and permissions"
      description="What Ask Amplychat may do in this workspace."
      aside={
        mode ? (
          <Badge tone="success" size="md">
            <ShieldCheck aria-hidden />
            Mode: <span>{MODE_LABEL[mode]}</span>
          </Badge>
        ) : policy.isPending ? (
          <Skeleton className="h-6 w-36 rounded-full" />
        ) : null
      }
    >
      {policy.isPending ? (
        <div role="status" className="space-y-2" aria-busy="true" aria-label="Loading the agent's mode">
          {/* Lines are 20 px apart, like the sentence's, and the sentence is about four lines on a phone. */}
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-5/6" />
          <Skeleton className="h-3 w-full sm:hidden" />
          <Skeleton className="h-3 w-1/3 sm:hidden" />
        </div>
      ) : policy.isError ? (
        <ErrorState error={policy.error} onRetry={() => void policy.refetch()} />
      ) : (
        <div className="space-y-3">
          {/* Only owners and admins reach this page (AgentSettingsPage), and only they may change the mode. */}
          <ToggleGroup
            size="xl"
            value={update.isPending ? update.variables.mode : policy.data.mode}
            onValueChange={(next) => {
              if (next === policy.data.mode || update.isPending) return;
              const { permissions, limits } = policy.data;
              update.mutate(
                { mode: next as AgentPolicy["mode"], permissions, limits },
                {
                  onSuccess: (saved) => toast.success(`Ask Amplychat: ${MODE_LABEL[saved.mode].toLowerCase()}`),
                  onError: (error) => toastError(error),
                },
              );
            }}
            aria-label="What Ask Amplychat may do"
            aria-describedby={hintId}
            className="w-full sm:w-auto"
          >
            <ToggleGroupItem value="read_only">{MODE_LABEL.read_only}</ToggleGroupItem>
            <ToggleGroupItem value="copilot">{MODE_LABEL.copilot}</ToggleGroupItem>
          </ToggleGroup>
          <p id={hintId} className="text-sm">
            {capabilitySentence(policy.data.mode, policy.data.permissions)}
          </p>
        </div>
      )}
    </SettingsCard>
  );
}

/** The search box's text once typing pauses, so each keystroke isn't a request. */
function useDebounced(value: string, ms = 300): string {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

/**
 * FR-AGT-07: every run, newest first; a row opens the run's full trace. C-066: search the
 * requests, filter by outcome (both in the API: GET …/agent/runs?status&q), page through.
 */
export function RunHistory() {
  const workspace = useCurrentWorkspace();
  const now = useNow();
  const [filter, setFilter] = useState("all");
  const [text, setText] = useState("");
  const q = useDebounced(text).trim();
  const statuses = RUN_FILTERS.find((option) => option.value === filter)?.statuses ?? [];
  const history = useAgentRunHistory(workspace.id, true, { statuses, q });
  const items = useMemo(() => history.data?.pages.flatMap((page) => page.items) ?? [], [history.data]);
  // A new search or filter starts again from its first page.
  const view = `${filter}|${q}`;
  const [paging, setPaging] = useState({ view, page: 0 });
  const page = paging.view === view ? paging.page : 0;
  const setPage = (update: (current: number) => number) => setPaging({ view, page: update(page) });
  const [openId, setOpenId] = useState<string | null>(null);
  const narrowed = filter !== "all" || q !== "";

  // A page here is a page of the API (10 runs); Next reads the next one when it isn't loaded yet.
  const pages = history.data?.pages ?? [];
  const shown = pages[page]?.items ?? [];
  const start = pages.slice(0, page).reduce((sum, loaded) => sum + loaded.items.length, 0);
  const hasNext = page + 1 < pages.length || Boolean(history.hasNextPage);
  const next = async () => {
    if (page + 1 >= pages.length) await history.fetchNextPage();
    setPage((current) => current + 1);
  };

  let content;
  if (history.isPending) {
    content = (
      <ul aria-busy="true" aria-label="Loading runs" className="space-y-2">
        {Array.from({ length: 4 }, (_, i) => (
          <li key={i} className="space-y-2 rounded-xl bg-field p-4">
            <Skeleton className="h-3 w-2/3" />
            <Skeleton className="h-3 w-1/3" />
          </li>
        ))}
      </ul>
    );
  } else if (history.isError) {
    content = <ErrorState error={history.error} onRetry={() => void history.refetch()} />;
  } else if (items.length === 0) {
    content = narrowed ? (
      <EmptyState
        title="No runs match"
        body="Try other words or another filter."
        action={
          <Button
            variant="secondary"
            onClick={() => {
              setText("");
              setFilter("all");
            }}
          >
            Show all runs
          </Button>
        }
      />
    ) : (
      <EmptyState
        title="No questions yet"
        body="When someone asks Amplychat a question, the run shows here with every step it took."
      />
    );
  } else {
    content = (
      <>
        <ul aria-label="Runs" data-testid="run-history" className="space-y-2">
          {shown.map((run) => (
            <li key={run.id}>
              <RunRow run={run} now={now} onOpen={() => setOpenId(run.id)} />
            </li>
          ))}
        </ul>
        <nav aria-label="Run history pages" className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-fg-secondary tabular-nums">
            Showing {start + 1}–{start + shown.length}
            {history.hasNextPage ? "" : ` of ${items.length}`} · Page {page + 1}
          </p>
          <div className="flex gap-2">
            <Button
              variant="secondary"
              aria-label="Previous page"
              disabled={page === 0}
              onClick={() => setPage((current) => Math.max(0, current - 1))}
            >
              <ChevronLeft aria-hidden /> Previous
            </Button>
            <Button
              variant="secondary"
              aria-label="Next page"
              disabled={!hasNext}
              loading={history.isFetchingNextPage}
              onClick={() => void next()}
            >
              Next <ChevronRight aria-hidden />
            </Button>
          </div>
        </nav>
      </>
    );
  }

  return (
    <SettingsCard
      id="run-history"
      icon={<MessageSquareText />}
      title="Run history"
      description="Every question asked in this workspace: its steps, tools, results and credits."
    >
      <div className="mb-4 flex flex-col gap-2 lg:flex-row lg:items-center">
        <SearchInput
          label="Search runs"
          placeholder="Search questions"
          value={text}
          onChange={(event) => setText(event.target.value)}
          size="xl"
          className="flex-1"
        />
        {/* `default` beside the 40 px search: its track is 40 px outside, so the edges line up (C-073).
            Below lg it is a row of its own that scrolls on phones, with the edge fade (UI-ISS-058). */}
        <ToggleGroup
          value={filter}
          onValueChange={setFilter}
          aria-label="Filter runs"
          className="mask-fade-x overflow-x-auto pe-4 scroll-pe-4 lg:w-auto lg:mask-none lg:pe-1 lg:scroll-pe-0"
        >
          {RUN_FILTERS.map((option) => (
            <ToggleGroupItem key={option.value} value={option.value} className="shrink-0">
              {option.label}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </div>
      {content}
      <RunDetailSheet runId={openId} onClose={() => setOpenId(null)} />
    </SettingsCard>
  );
}

function RunRow({ run, now, onOpen }: { run: AgentRun; now: Date; onOpen: () => void }) {
  const workspace = useCurrentWorkspace();
  const time = relativeTime(run.created_at, now);
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex min-h-14 w-full items-center gap-3 rounded-xl border border-line px-4 py-3 text-left hover:bg-hover"
      aria-label={`Open the run: ${run.request}`}
    >
      <span aria-hidden className="hidden size-9 shrink-0 place-items-center rounded-lg bg-raised text-fg-secondary sm:grid">
        <MessageSquareText className="size-4" />
      </span>
      <span className="min-w-0 flex-1 space-y-1">
        <span className="line-clamp-2 block text-sm font-medium break-words">{run.request}</span>
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-fg-secondary">
          <RunStatusChip status={run.status} />
          <span>{run.requested_by?.name ?? "Former member"}</span>
          <span aria-hidden>·</span>
          <time dateTime={run.created_at} title={formatDayTime(run.created_at, workspace.timezone, now)}>
            {time === "now" ? "just now" : time}
          </time>
        </span>
      </span>
      <Badge size="md" shape="tag" className="tabular-nums">
        {creditsText(run.credits)}
      </Badge>
      <ChevronRight className="size-4 shrink-0 text-fg-secondary" aria-hidden />
    </button>
  );
}

/** One run's trace in a side sheet (full screen on phones). */
function RunDetailSheet({ runId, onClose }: { runId: string | null; onClose: () => void }) {
  const workspace = useCurrentWorkspace();
  const now = useNow();
  const run = useAgentRun(workspace.id, runId, runId !== null);
  const returnFocus = useReturnFocus();
  return (
    <Sheet open={runId !== null} onOpenChange={(open) => (open ? null : onClose())}>
      <SheetContent
        size="panel"
        aria-describedby={undefined}
        onOpenAutoFocus={returnFocus.onOpenAutoFocus}
        onCloseAutoFocus={returnFocus.onCloseAutoFocus}
        className="gap-0"
        data-testid="run-detail"
      >
        <SheetHeader className="h-14 shrink-0 justify-center border-b border-line py-0 pl-4">
          <SheetTitle className="truncate">Run</SheetTitle>
        </SheetHeader>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          {run.isPending ? (
            <RunTraceSkeleton />
          ) : run.isError ? (
            <ErrorState error={run.error} onRetry={() => void run.refetch()} />
          ) : (
            <RunTrace run={run.data} slug={workspace.slug} timeZone={workspace.timezone} now={now} onNavigate={onClose} />
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
