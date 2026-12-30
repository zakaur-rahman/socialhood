"use client";

import { Check, Clock, MessageSquareReply, Undo2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { toApiError } from "@/lib/api/errors";
import { useApprovePost, useSendBackPost } from "@/lib/api/queries/scheduledPosts";
import type { ScheduledPost } from "@/lib/publishing/types";
import { toastError } from "@/lib/toast-error";
import { formatDayTime } from "@/lib/tz";

import { YouTubeQuestions } from "./YouTubeOptions";

/** SendBackRequest.note (apps/api models/publishing.REVIEW_NOTE_MAX_CHARS). */
export const NOTE_MAX = 500;

/**
 * GR-48: a post waiting for approval says so; owners and admins approve it or send it back with
 * an optional note. A post sent back shows that note on the draft, so its author sees why.
 * Approving a post whose time has passed asks for a new time (change it under When, then
 * approve) or Publish now. A YouTube post an AI app prepared (C-247) comes with YouTube's two
 * questions open: the person approving answers them here.
 */
export function ApprovalPanel({
  post,
  wid,
  canApprove,
  timeZone,
  now,
}: {
  post: ScheduledPost;
  wid: string;
  /** Owners and admins (publishing.manage). */
  canApprove: boolean;
  timeZone: string;
  now: Date;
}) {
  const approve = useApprovePost(wid, post.id);
  const sendBack = useSendBackPost(wid, post.id);
  const [timePassed, setTimePassed] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [note, setNote] = useState("");
  const [kids, setKids] = useState<boolean | null>(null);
  const [ai, setAi] = useState<boolean | null>(null);

  if (post.status === "draft" && post.review_note) {
    return (
      <Alert variant="outline" tone="warning" icon={<MessageSquareReply />} className="mt-4" data-testid="review-note">
        <AlertTitle>Sent back for changes</AlertTitle>
        <AlertDescription className="whitespace-pre-line">{post.review_note}</AlertDescription>
      </Alert>
    );
  }
  if (post.status !== "pending_approval") return null;

  const asks = post.targets.some(
    ({ options }) => options && (options.made_for_kids === null || options.synthetic_media === null),
  );
  const unanswered = asks && (kids === null || ai === null);
  // `now` is rounded down, so a post for "now" can look up to a tick away: this minute counts as due.
  const due = Boolean(post.publish_at && new Date(post.publish_at).getTime() < now.getTime() + 60_000);

  const onApprove = (body: { now?: boolean }) =>
    approve.mutate({ now: false, ...body, ...(asks ? { made_for_kids: kids, synthetic_media: ai } : {}) }, {
      onSuccess: (saved) => {
        setTimePassed(null);
        if (body.now) toast.success("Approved. Publishing started.");
        else toast.success(saved.publish_at ? `Approved. It publishes ${formatDayTime(saved.publish_at, timeZone)}.` : "Approved.");
      },
      onError: (caught) => {
        const error = toApiError(caught);
        if (error.status === 409 && error.code === "conflict") setTimePassed(error.detail ?? error.message);
        else toastError(error);
      },
    });

  const onSendBack = () =>
    sendBack.mutate(
      { note: note.trim() || null },
      {
        onSuccess: () => {
          setSending(false);
          setNote("");
          toast.success("Sent back to drafts.");
        },
        onError: (caught) => toastError(caught),
      },
    );

  const when = post.publish_at ? formatDayTime(post.publish_at, timeZone, now) : null;
  return (
    <Alert variant="outline" tone="warning" icon={<Clock />} className="mt-4" data-testid="approval-panel">
      <AlertTitle>Waiting for approval</AlertTitle>
      <AlertDescription>
        {canApprove
          ? due
            ? "Approve it to publish it now, or send it back with a note."
            : `Approve it to publish ${when ?? "at its time"}, or send it back with a note.`
          : "An owner or admin will approve it or send it back. You can still edit it."}
      </AlertDescription>
      {canApprove ? (
        <div className="mt-3 space-y-3">
          {asks ? (
            <div className="space-y-4 text-fg" data-testid="approval-youtube">
              <p className="text-sm text-fg-secondary">Watch the video below, then answer YouTube&apos;s two questions to approve it.</p>
              <YouTubeQuestions
                kidsId="approval-youtube-kids"
                aiId="approval-youtube-ai"
                kids={kids}
                ai={ai}
                onChange={(patch) => {
                  if (patch.made_for_kids !== undefined) setKids(patch.made_for_kids);
                  if (patch.synthetic_media !== undefined) setAi(patch.synthetic_media);
                }}
              />
            </div>
          ) : null}
          {timePassed ? (
            <p role="alert" className="text-sm text-warning">
              {timePassed}
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {timePassed || due ? (
              <Button size="sm" onClick={() => onApprove({ now: true })} loading={approve.isPending} disabled={unanswered}>
                {timePassed ? "Publish now" : "Approve and publish now"}
              </Button>
            ) : (
              <Button size="sm" onClick={() => onApprove({})} loading={approve.isPending} disabled={unanswered}>
                <Check aria-hidden /> Approve
              </Button>
            )}
            <Button size="sm" variant="secondary" onClick={() => setSending(true)} disabled={approve.isPending}>
              <Undo2 aria-hidden /> Send back
            </Button>
          </div>
        </div>
      ) : null}
      <Dialog open={sending} onOpenChange={setSending}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Send this post back?</DialogTitle>
            <DialogDescription>It goes back to drafts. Its author sees your note.</DialogDescription>
          </DialogHeader>
          <Field id="review-note-input">
            <FieldLabel>Note (optional)</FieldLabel>
            <Textarea
              id="review-note-input"
              value={note}
              maxLength={NOTE_MAX}
              rows={3}
              onChange={(event) => setNote(event.target.value)}
              placeholder="What to change"
            />
            <FieldDescription>
              {note.length} / {NOTE_MAX}
            </FieldDescription>
          </Field>
          <DialogFooter>
            <Button variant="secondary" onClick={() => setSending(false)}>
              Cancel
            </Button>
            <Button onClick={onSendBack} loading={sendBack.isPending}>
              Send back
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Alert>
  );
}
