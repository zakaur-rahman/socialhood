"use client";

import { Check } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { visualPath, workspaceHref } from "@/lib/agent/routes";
import { useAgentApprovals } from "@/lib/api/queries";
import type { ProposalCard } from "@/lib/api/types";
import { errorMessage } from "@/lib/copy";
import { CARD_TITLE, META } from "@/styles/tokens";

import { ApprovalPanel, ProposalIcon } from "./ApprovalPanel";

const REGION: Record<ProposalCard["kind"], string> = {
  flow_proposal: "Automation proposal",
  segment_proposal: "Segment proposal",
  change: "Proposed change",
};

/**
 * GR-36: a write the agent proposed, in an Ask answer. It says in plain words what will happen
 * (the flow's steps, or the segment's filters and how many people match) and, beside it, whether
 * a member has approved it yet. The approval's state is read from the API, so the card is right
 * after a reload and for whoever else opens the run. Nothing is saved until Approve.
 * C-231: a change card without an approval was saved at once (a draft post): it shows as done,
 * with a link to it.
 */
export function ProposalCardView({
  card,
  wid,
  runId,
  slug,
  timeZone,
  now,
  onOpen,
}: {
  card: ProposalCard;
  wid: string | undefined;
  runId: string | undefined;
  slug: string;
  timeZone: string;
  now: Date;
  onOpen?: () => void;
}) {
  const done = card.kind === "change" && !card.approval_id;
  const approvals = useAgentApprovals(wid ?? "", { status: "all", runId }, Boolean(wid && runId && !done));
  const approval = approvals.data?.items.find((item) => item.id === card.approval_id);
  const tool = card.kind === "change" ? card.tool : card.kind === "segment_proposal" ? "propose_segment" : "propose_flow";
  const path = done ? visualPath(card.route) : null;

  return (
    <Card
      asChild
      padding="standard"
      className="space-y-3 bg-hover"
    >
      <section aria-label={done ? "Change" : REGION[card.kind]} data-testid={`action-${card.kind}`}>
        <div className="flex items-start gap-3">
          <ProposalIcon tool={tool} />
          <div className="min-w-0 flex-1">
            <h3 className={`${CARD_TITLE} break-words`}>{card.title}</h3>
            <p className={META}>
              {card.note ?? (done ? "Saved." : card.kind === "change" ? "Nothing changes until you approve it." : "Nothing is saved until you approve it.")}
            </p>
          </div>
        </div>
        <ul className="space-y-1 text-sm" aria-label={done ? "What changed" : "What will happen"} data-testid="proposal-lines">
          {card.lines.map((line, index) => (
            <li key={`${index}:${line}`} className="break-words">
              {line}
            </li>
          ))}
        </ul>
        {card.kind === "segment_proposal" ? (
          <p className={META} data-testid="proposal-count">
            {card.match_count === 1 ? "1 person matches" : `${card.match_count} people match`} when proposed
          </p>
        ) : null}
        {done ? (
          <div className="flex flex-wrap items-center gap-3" data-testid="change-done">
            <span className="inline-flex items-center gap-1.5 text-sm">
              <Check className="size-4 shrink-0 text-success" aria-hidden />
              Done
            </span>
            {path ? (
              <Button asChild variant="secondary">
                <Link href={workspaceHref(slug, path)} onClick={onOpen}>
                  {card.label}
                </Link>
              </Button>
            ) : null}
          </div>
        ) : approval && wid ? (
          <ApprovalPanel wid={wid} slug={slug} approval={approval} timeZone={timeZone} now={now} onOpen={onOpen} />
        ) : approvals.isError ? (
          <p role="alert" className="text-xs text-danger-fg">
            {errorMessage(approvals.error)}
          </p>
        ) : approvals.isPending && wid ? (
          <div role="status" aria-busy="true" aria-label="Checking whether this was approved">
            <Skeleton className="h-8 w-40" />
          </div>
        ) : null}
      </section>
    </Card>
  );
}
