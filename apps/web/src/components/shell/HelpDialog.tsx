"use client";

import { usePathname } from "next/navigation";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { useReturnFocusOr } from "@/components/automations/return-focus";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { useMe, useSendHelpMessage } from "@/lib/api/queries";
import type { HelpMessage } from "@/lib/api/types";
import { SUPPORT_EMAIL } from "@/lib/copy";
import { toastError } from "@/lib/toast-error";
import { useCurrentWorkspace } from "@/lib/workspace";

const KINDS: { value: HelpMessage["kind"]; label: string; hint: string }[] = [
  { value: "question", label: "Question", hint: "What are you trying to do?" },
  { value: "problem", label: "Problem", hint: "What happened, and what did you expect?" },
  { value: "idea", label: "Idea", hint: "What would make Amplychat better for you?" },
];

/**
 * C-237: Help in the sidebar. The message is emailed to support with who sent it and from which
 * page, so the member doesn't need an email app. What was typed is kept until it is sent, so
 * closing the box or a failed send loses nothing.
 */
export function HelpDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const workspace = useCurrentWorkspace();
  const pathname = usePathname();
  const email = useMe().data?.email;
  const send = useSendHelpMessage(workspace.id);
  const [kind, setKind] = useState<HelpMessage["kind"]>("question");
  const [message, setMessage] = useState("");
  // On a phone the drawer that opened it is gone, so focus goes to the menu button.
  const returnFocus = useReturnFocusOr(() => document.querySelector<HTMLElement>('[aria-label="Open menu"]'));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    send.mutate(
      { kind, message, page: (pathname ?? "").slice(0, 300) },
      {
        onSuccess: () => {
          setMessage("");
          setKind("question");
          onOpenChange(false);
          toast.success(email ? `Sent. We'll reply to ${email}.` : "Sent. We'll reply by email.");
        },
        onError: (error) => toastError(error),
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent {...returnFocus}>
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Help and feedback</DialogTitle>
            <DialogDescription>Ask a question, report a problem or share an idea. We read every message.</DialogDescription>
          </DialogHeader>
          <ToggleGroup type="single" variant="chips" aria-label="What it's about" value={kind} onValueChange={(next) => next && setKind(next as HelpMessage["kind"])}>
            {KINDS.map((item) => (
              <ToggleGroupItem key={item.value} value={item.value}>
                {item.label}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <Field>
            <FieldLabel>What&apos;s on your mind?</FieldLabel>
            <Textarea
              value={message}
              onChange={(event) => setMessage(event.target.value)}
              placeholder={KINDS.find((item) => item.value === kind)?.hint}
              rows={5}
              maxLength={4000}
            />
            <FieldDescription>
              We also get your name, email, workspace, plan and the page you&apos;re on. Prefer email? Write to{" "}
              <a href={`mailto:${SUPPORT_EMAIL}`} className="text-brand-fg underline underline-offset-4">
                {SUPPORT_EMAIL}
              </a>
              .
            </FieldDescription>
          </Field>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={send.isPending} disabled={!message.trim()}>
              Send
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
