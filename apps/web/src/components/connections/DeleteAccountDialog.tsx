"use client";

import { useState } from "react";

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { cardInsetVariants } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError } from "@/lib/api/errors";
import type { SocialAccount } from "@/lib/api/types";

export type DeleteMode = "disconnect" | "remove";

/** What deleting an account's data removes, and what stays (C-067); C-214: after 15 days (YouTube: within 7, C-242). */
export const DELETED_FOR_ACCOUNT = [
  "Its conversations, messages and contacts",
  "Its comments, posts and post stats",
  "Automations for this account, and its scheduled messages and posts",
  "Photos and files received or sent in its messages",
] as const;

export const KEPT_FOR_ACCOUNT = [
  "Your knowledge base and AI settings",
  "Workspace settings, members and billing",
  "Your other accounts and their data",
] as const;

/** What the member types: the handle, else the number, else the name (as the API asks). */
export function confirmationTarget(account: SocialAccount): string {
  if (account.username) return `@${account.username}`;
  return account.phone_number ?? account.display_name ?? "this account";
}

const digits = (value: string) => value.replace(/\D/g, "");

/** The handle with or without "@" in any case, or the number with any spacing or "+". */
export function confirms(account: SocialAccount, typed: string): boolean {
  const given = typed.trim();
  if (!given) return false;
  if (account.username && given.replace(/^@+/, "").toLowerCase() === account.username.toLowerCase()) return true;
  if (account.phone_number && digits(given) !== "" && digits(given) === digits(account.phone_number)) return true;
  return given.toLowerCase() === confirmationTarget(account).toLowerCase();
}

/** How long the deletion waits, in words. */
export const deletedWhen = (account: SocialAccount) => (account.platform === "youtube" ? "within 7 days" : "after 15 days");

/** D-09: the one menu item that opens this dialog, for both modes. */
export const DELETE_ACCOUNT_LABEL = "Delete account and data";

const COPY: Record<DeleteMode, { action: string; title: (handle: string) => string; lead: (handle: string, when: string) => string }> = {
  disconnect: {
    action: "Disconnect and delete",
    title: (handle) => `Disconnect ${handle} and delete its data?`,
    lead: (handle, when) =>
      `Amplychat disconnects ${handle} now and cancels its scheduled messages and posts. Everything stored for it is permanently deleted ${when}. Reconnect before then to keep it.`,
  },
  remove: {
    action: "Remove account",
    title: (handle) => `Remove ${handle}?`,
    lead: (handle, when) =>
      `Amplychat permanently deletes ${handle} and everything stored for it ${when}. Reconnect before then to keep it.`,
  },
};

/**
 * C-067: deleting a connected account's data (Disconnect and delete) and removing a disconnected or
 * sandbox one share this dialog: what goes and what stays, then the account's handle or number typed
 * to confirm. `onConfirm` resolves once the API accepted it; a 422 on `confirm` shows under the field.
 * D-09: the card's menu opens it ("Delete account and data"), so the caller owns `open`.
 */
export function DeleteAccountDialog({
  account,
  handle,
  mode,
  pending,
  open,
  onOpenChange: setOpen,
  onCloseAutoFocus,
  onConfirm,
}: {
  account: SocialAccount;
  handle: string;
  mode: DeleteMode;
  pending: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Where focus goes when the dialog closes: the menu button that opened it (it has no trigger). */
  onCloseAutoFocus?: (event: Event) => void;
  onConfirm: (confirm: string) => Promise<void>;
}) {
  const [typed, setTyped] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const copy = COPY[mode];
  const target = confirmationTarget(account);
  const matches = confirms(account, typed);
  const inputId = `confirm-delete-${account.id}`;

  const onOpenChange = (next: boolean) => {
    if (pending) return;
    setOpen(next);
  };

  // Each opening starts with an empty field and no error.
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setTyped("");
      setFieldError(null);
    }
  }

  const submit = async () => {
    if (!matches || pending) return;
    try {
      await onConfirm(typed.trim());
      setOpen(false);
    } catch (error) {
      const field = error instanceof ApiError ? error.errors.find((e) => e.field === "confirm") : undefined;
      if (field) setFieldError(field.message);
    }
  };

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent onCloseAutoFocus={onCloseAutoFocus}>
        <AlertDialogHeader>
          <AlertDialogTitle>{copy.title(handle)}</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className="space-y-3">
              <p>{copy.lead(handle, deletedWhen(account))}</p>
              <div className="grid gap-3 sm:grid-cols-2">
                <section aria-label="Deleted" className="rounded-lg border border-danger-line p-3">
                  <p className="font-medium text-fg">Deleted</p>
                  <ul className="mt-1 list-disc space-y-1 pl-4">
                    {DELETED_FOR_ACCOUNT.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </section>
                <section aria-label="Kept" className={cardInsetVariants({ padding: "compact" })}>
                  <p className="font-medium text-fg">Kept</p>
                  <ul className="mt-1 list-disc space-y-1 pl-4">
                    {KEPT_FOR_ACCOUNT.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </section>
              </div>
            </div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        <form
          noValidate
          className="space-y-1.5"
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <Label htmlFor={inputId}>
            Type <span className="font-semibold text-fg">{target}</span> to confirm
          </Label>
          <Input
            id={inputId}
            autoComplete="off"
            spellCheck={false}
            value={typed}
            aria-invalid={!!fieldError}
            aria-describedby={fieldError ? `${inputId}-error` : undefined}
            onChange={(event) => {
              setTyped(event.target.value);
              setFieldError(null);
            }}
          />
          {fieldError ? (
            <p id={`${inputId}-error`} role="alert" className="text-sm text-danger-fg">
              {fieldError}
            </p>
          ) : null}
        </form>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={pending}>Cancel</AlertDialogCancel>
          <Button type="button" variant="destructive" disabled={!matches || pending} onClick={() => void submit()}>
            {pending ? "Deleting…" : copy.action}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
