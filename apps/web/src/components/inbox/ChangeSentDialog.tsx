"use client";

import { useState } from "react";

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
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { useChangeSent } from "@/lib/api/queries";
import type { Message } from "@/lib/api/types";

export type SentChange = { message: Message; action: "edit" | "unsend" };

/** C-240: edit or unsend a message we sent (Telegram). It stays open until the platform answered. */
export function ChangeSentDialog({
  wid,
  conversationId,
  customer,
  change,
  onClose,
}: {
  wid: string;
  conversationId: string;
  customer: string;
  change: SentChange | null;
  onClose: () => void;
}) {
  const save = useChangeSent(wid, conversationId);
  const onOpenChange = (open: boolean) => (open || save.isPending ? undefined : onClose());
  const run = (message: Message, text: string | null) => save.mutate({ message, text }, { onSuccess: onClose });

  return (
    <>
      <Dialog open={change?.action === "edit"} onOpenChange={onOpenChange}>
        <DialogContent>
          {change?.action === "edit" ? (
            <EditForm
              key={change.message.id}
              text={change.message.text ?? ""}
              customer={customer}
              saving={save.isPending}
              onCancel={onClose}
              onSave={(text) => run(change.message, text)}
            />
          ) : null}
        </DialogContent>
      </Dialog>
      <AlertDialog open={change?.action === "unsend"} onOpenChange={onOpenChange}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Unsend this message?</AlertDialogTitle>
            <AlertDialogDescription>
              It disappears from your chat with {customer}, who may have read it already. You can&apos;t undo this.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={save.isPending}>Keep it</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={save.isPending}
              onClick={(event) => {
                event.preventDefault(); // closes once it is gone, not before
                if (change) run(change.message, null);
              }}
            >
              {save.isPending ? "Unsending…" : "Unsend"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

function EditForm({
  text,
  customer,
  saving,
  onCancel,
  onSave,
}: {
  text: string;
  customer: string;
  saving: boolean;
  onCancel: () => void;
  onSave: (text: string) => void;
}) {
  const [value, setValue] = useState(text);
  const next = value.trim();
  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault();
        if (next && next !== text) onSave(next);
      }}
    >
      <DialogHeader>
        <DialogTitle>Edit message</DialogTitle>
        <DialogDescription>{customer} sees the new text, marked as edited.</DialogDescription>
      </DialogHeader>
      <Textarea
        aria-label="Message"
        value={value}
        onChange={(event) => setValue(event.target.value)}
        maxLength={4096}
        rows={4}
        autoFocus
      />
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" disabled={saving || !next || next === text}>
          {saving ? "Saving…" : "Save"}
        </Button>
      </DialogFooter>
    </form>
  );
}
