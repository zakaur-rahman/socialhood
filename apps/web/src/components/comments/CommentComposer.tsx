"use client";

import { Send, Sparkles, Undo2 } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useId, useRef, useState, type KeyboardEvent } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { CardInset } from "@/components/ui/card";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useSuggestCommentReply } from "@/lib/api/queries";
import {
  authorName,
  byteLength,
  formatCount,
  PRIVATE_REPLY_MAX_BYTES,
  REPLY_MAX_CHARS,
} from "@/lib/comments/format";
import type { Platform, PostComment } from "@/lib/api/types";
import { PLATFORM_LABEL } from "@/lib/inbox/format";
import { cn } from "@/lib/utils";
import { uuid } from "@/lib/uuid";

/** Messenger's text limit for a private reply on a Page (unverified, GR-29). */
const FACEBOOK_PRIVATE_REPLY_MAX = 2000;

export type ComposerKind = "reply" | "dm";

/**
 * The inline composer under a comment (UX-SCR-05): a public reply, or the one private reply (a DM).
 * Enter sends, Shift+Enter adds a line, Esc cancels. A retry of the same text reuses its
 * Idempotency-Key, so a dropped answer never posts twice (TR-API-05). AI suggest (C-241) fills the box
 * from the comment, its thread, the post and the knowledge base; Undo brings back what was there.
 */
export function CommentComposer({
  wid,
  slug,
  kind,
  comment,
  pending,
  error,
  onSend,
  onCancel,
  initialText = "",
  platform = "instagram",
}: {
  wid: string;
  slug: string;
  kind: ComposerKind;
  comment: PostComment;
  pending: boolean;
  error: string | null;
  onSend: (text: string, idempotencyKey: string) => void;
  onCancel: () => void;
  /** A reply prepared by Ask Amplychat (FR-AGT-03); the member edits and sends it. */
  initialText?: string;
  /** GR-29: the post's platform. A Page counts a private reply in characters (2,000), Instagram in bytes. */
  platform?: Platform;
}) {
  const id = useId();
  const [text, setText] = useState(initialText);
  const box = useRef<HTMLTextAreaElement>(null);
  const suggest = useSuggestCommentReply(wid, comment.id);
  const [filled, setFilled] = useState<{ before: string; after: string } | null>(null);
  const last = useRef<{ text: string; key: string } | null>(null);
  const name = authorName(comment);
  const trimmed = text.trim();
  const inBytes = kind === "dm" && platform !== "facebook";
  const size = inBytes ? byteLength(trimmed) : trimmed.length;
  const limit = kind === "dm" ? (platform === "facebook" ? FACEBOOK_PRIVATE_REPLY_MAX : PRIVATE_REPLY_MAX_BYTES) : REPLY_MAX_CHARS;
  const over = size > limit;
  const canSend = trimmed.length > 0 && !over && !pending;

  const fill = (before: string, after: string) => {
    setText(after);
    setFilled(before === after ? null : { before, after });
    box.current?.focus();
  };

  const suggestReply = () => {
    const before = text;
    suggest.mutate(kind, {
      onSuccess: (draft) => {
        if (!draft.text) return; // what is missing shows under the box
        if (box.current?.value !== before) {
          toast("You typed while the AI was writing, so your text was kept. Ask again if you like.");
          return;
        }
        fill(before, draft.text);
      },
    });
  };

  const send = () => {
    if (!canSend) return;
    const key = last.current?.text === trimmed ? last.current.key : uuid();
    last.current = { text: trimmed, key };
    onSend(trimmed, key);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send();
    } else if (event.key === "Escape") {
      event.preventDefault();
      onCancel();
    }
  };

  const label = kind === "dm" ? `Private reply to ${name}` : `Public reply to ${name}`;
  return (
    <CardInset padding="compact" className="mt-2" data-testid={`composer-${kind}`}>
      <Field id={id} invalid={over || undefined} className="gap-2">
        <FieldLabel className="sr-only">{label}</FieldLabel>
        {kind === "dm" ? (
          <FieldDescription className="px-1">
            Sent as a DM to {name}. {PLATFORM_LABEL[platform]} allows one private reply per comment, within 7 days of it.
          </FieldDescription>
        ) : null}
        <Textarea
          ref={box}
          aria-busy={suggest.isPending}
          autoFocus
          rows={2}
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder={kind === "dm" ? "Write a DM…" : "Reply publicly…"}
          // The field recipe (DESIGN_SYSTEM §8.2); two lines tall, as with rows={2}, growing to 160 px.
          className="max-h-40 min-h-16 resize-none"
        />
        <FieldError className="px-1">{error}</FieldError>
        {suggest.data?.missing_info ? (
          <p role="status" className="px-1 text-xs text-fg-secondary">
            To answer this, the AI needs: {suggest.data.missing_info}.{" "}
            <Link href={`/w/${slug}/knowledge` as Route} className="font-medium text-brand-fg underline-offset-4 hover:underline">
              Add it to Knowledge
            </Link>
          </p>
        ) : null}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button variant="soft" size="sm" loading={suggest.isPending} onClick={suggestReply}>
                  <Sparkles aria-hidden />
                  AI suggest
                </Button>
              </TooltipTrigger>
              <TooltipContent>Write a reply from the comment, its thread and the post (2 AI credits)</TooltipContent>
            </Tooltip>
            {filled && text === filled.after ? (
              <Button variant="ghost" size="sm" className="text-fg-secondary" onClick={() => fill(filled.before, filled.before)}>
                <Undo2 aria-hidden /> Undo
              </Button>
            ) : null}
          </div>
          <FieldDescription className={cn("ml-auto px-1 tabular-nums", over && "text-danger-fg")}>
            {formatCount(size)} / {formatCount(limit)}
            {inBytes ? " bytes" : ""}
          </FieldDescription>
          <div className="ml-auto flex gap-2">
            <Button variant="ghost" size="sm" onClick={onCancel}>
              Cancel
            </Button>
            <Button size="sm" disabled={!canSend && !pending} loading={pending} onClick={send}>
              <Send aria-hidden />
              {kind === "dm" ? "Send DM" : "Send reply"}
            </Button>
          </div>
        </div>
      </Field>
    </CardInset>
  );
}
