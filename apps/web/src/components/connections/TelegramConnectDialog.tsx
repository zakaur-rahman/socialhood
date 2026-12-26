"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Spinner } from "@/components/ui/spinner";
import { useSocialAccounts } from "@/lib/api/queries";
import type { SocialAccount, TelegramConnectStart } from "@/lib/api/types";

const CHECK_EVERY_MS = 3000;

const connectedTelegram = (accounts: SocialAccount[] | undefined) =>
  (accounts ?? []).filter((account) => account.platform === "telegram" && account.status === "active");

/**
 * C-239: connecting Telegram happens in Telegram, on the business's own account, so this says what
 * to do there and waits. The bot asks before anything is linked; the account then turns up in the
 * list, which is read every 3 seconds while the dialog is open.
 */
export function TelegramConnectDialog({ wid, start, onClose }: { wid: string; start: TelegramConnectStart | null; onClose: () => void }) {
  return (
    <Dialog open={start !== null} onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent data-testid="telegram-connect-dialog">
        {start ? <Steps wid={wid} start={start} onClose={onClose} /> : null}
      </DialogContent>
    </Dialog>
  );
}

function Steps({ wid, start, onClose }: { wid: string; start: TelegramConnectStart; onClose: () => void }) {
  const { data, refetch } = useSocialAccounts(wid);
  // Another Telegram account may be connected already: only a new connection counts.
  const [before] = useState(() => new Set(connectedTelegram(data).map((account) => `${account.id} ${account.connected_at}`)));
  const added = connectedTelegram(data).find((account) => !before.has(`${account.id} ${account.connected_at}`));

  useEffect(() => {
    const timer = setInterval(() => void refetch(), CHECK_EVERY_MS);
    return () => clearInterval(timer);
  }, [refetch]);

  useEffect(() => {
    if (!added) return;
    toast.success(`${added.username ? `@${added.username}` : (added.display_name ?? "Telegram")} is connected`);
    onClose();
  }, [added, onClose]);

  return (
    <>
      <DialogHeader>
        <DialogTitle>Connect Telegram</DialogTitle>
        <DialogDescription>Use the Telegram account your customers write to. You stay in control of which chats we see.</DialogDescription>
      </DialogHeader>
      <div className="flex items-start gap-4">
        <ol className="flex-1 list-decimal space-y-3 ps-5 text-sm marker:text-fg-secondary">
          <li>
            Open <span className="font-medium">@{start.bot_username}</span> in Telegram and press Start.
          </li>
          <li>Read what is shared, then press Connect.</li>
          <li>
            In Telegram, go to Settings › Telegram Business › Chatbots, add{" "}
            <span className="font-medium">@{start.bot_username}</span> and turn on only these permissions:
            <ul className="mt-1.5 list-disc space-y-0.5 ps-4">
              <li>Reply to Messages</li>
              <li>Mark Messages as Read</li>
              <li>Delete Sent Messages, to unsend your own replies</li>
            </ul>
          </li>
        </ol>
        <figure className="hidden shrink-0 flex-col items-center gap-1.5 sm:flex">
          {/* eslint-disable-next-line @next/next/no-img-element -- an inline SVG address; nothing to optimise */}
          <img src={start.qr} alt="QR code that opens the bot in Telegram" className="size-36 rounded-lg" />
          <figcaption className="text-xs text-fg-secondary">Scan with your phone</figcaption>
        </figure>
      </div>
      <p role="status" className="flex items-center gap-2 text-xs text-fg-secondary">
        <Spinner aria-hidden /> Waiting for Telegram. This link works for one hour.
      </p>
      <DialogFooter>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
        <Button asChild>
          <a href={start.url} target="_blank" rel="noreferrer">
            Open Telegram
          </a>
        </Button>
      </DialogFooter>
    </>
  );
}
