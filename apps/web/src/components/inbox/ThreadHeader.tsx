"use client";

import { ArrowLeft, EllipsisVertical, PanelRight } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { PlatformGlyph } from "@/components/connections/PlatformGlyph";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Conversation } from "@/lib/api/types";
import { contactName, ESCALATION_LABEL, PLATFORM_LABEL, platformContactUrl } from "@/lib/inbox/format";
import { cn } from "@/lib/utils";
import { ITEM_TITLE } from "@/styles/tokens";

import { ContactAvatar } from "./ContactAvatar";
import { ReplyWindowChip } from "./ReplyWindowChip";

const AI_LABEL = { off: "AI: Off", suggest: "AI: Suggest", auto: "AI: Auto" } as const;

/** Platform colours are for glyphs and fills, never text (DESIGN_SYSTEM §1.6). */
const PLATFORM_GLYPH = {
  instagram: "text-instagram",
  whatsapp: "text-whatsapp",
  facebook: "text-facebook",
  web: "text-web",
  telegram: "text-telegram",
} as const;

type Props = {
  conversation: Conversation;
  now: Date;
  /** Phones: the back button to the list. */
  backHref?: Route;
  /** The context panel is showing (inline or as a sheet). */
  detailsOpen: boolean;
  onToggleDetails: () => void;
  onArchive: (archived: boolean) => void;
  onMarkUnread: () => void;
  /** GR-45: open the snooze dialog, and bring a snoozed conversation back now. */
  onSnooze?: () => void;
  onUnsnooze?: () => void;
  /** The one AI mode control (a compact menu); without it the header shows a read-only chip. */
  aiControl?: ReactNode;
  /** GR-20: who has the conversation, as a menu to change it. */
  assigneeControl?: ReactNode;
  /** GR-32 and GR-33: commerce actions in the More menu (create an order, send a product). */
  commerceActions?: readonly { key: string; label: string; onSelect: () => void }[];
};

/**
 * UX-INB-05, re-arranged (C-063): who (avatar, name, handle, platform and our linked account),
 * the reply-window chip beside the name, then the AI mode menu, the context panel toggle and the
 * conversation's other actions. Scheduling is only in the composer ("Schedule message", D-15).
 *
 * The header follows the thread pane's width, not the viewport's (a container query: the pane is
 * 370 px on a tablet and 395 px at 1280 px with the panel open). The name keeps at least 80 px and
 * the other items move first (UI-ISS-019): below 672 px "Needs you" goes to the handle line
 * (without its reason, which screen readers still hear); below 576 px the window chip joins it,
 * without "Window:", and the AI menu shows as its icon; below 352 px the panel toggle moves into
 * More. From 672 px it is C-063's layout.
 */
export function ThreadHeader({
  conversation,
  now,
  backHref,
  detailsOpen,
  onToggleDetails,
  onArchive,
  onMarkUnread,
  onSnooze,
  onUnsnooze,
  aiControl,
  assigneeControl,
  commerceActions,
}: Props) {
  const name = contactName(conversation.contact, conversation.platform);
  const platform = PLATFORM_LABEL[conversation.platform];
  const account = conversation.social_account.username
    ? `@${conversation.social_account.username}`
    : conversation.social_account.display_name;
  const paused = conversation.ai.paused_until && new Date(conversation.ai.paused_until) > now;
  const archived = conversation.status === "archived";
  const reason = conversation.needs_human_reason ? `: ${ESCALATION_LABEL[conversation.needs_human_reason]}` : "";
  // The panel toggle is hidden on the narrowest phones (CSS); More offers it then.
  const detailsRef = useRef<HTMLButtonElement>(null);
  const [detailsInMenu, setDetailsInMenu] = useState(false);

  return (
    <header className="@container/header shrink-0 border-b border-line bg-panel">
      <div className="@container/row flex h-16 items-center gap-2 px-4 @md/header:gap-3">
        {backHref ? (
          <Button asChild variant="ghost" size="icon-lg" className="-ml-2 text-fg-secondary">
            <Link href={backHref} aria-label="Back to conversations">
              <ArrowLeft className="size-5" aria-hidden />
            </Link>
          </Button>
        ) : null}
        <ContactAvatar
          id={conversation.contact.id}
          name={name}
          pictureUrl={conversation.contact.profile_picture_url}
          platform={conversation.platform}
          size={40}
        />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-center gap-2">
            {/* On a phone the list pane is gone, so the contact's name is the page's heading. */}
            {backHref ? (
              <h1 className={cn(ITEM_TITLE, "min-w-20 truncate @xl/header:min-w-0")}>{name}</h1>
            ) : (
              <h2 className={cn(ITEM_TITLE, "min-w-20 truncate @xl/header:min-w-0")}>{name}</h2>
            )}
            <ReplyWindowChip window={conversation.reply_window} now={now} className="hidden @xl/header:inline-flex" />
            {conversation.needs_human ? (
              <Badge tone="danger" size="md" className="hidden @2xl/header:inline-flex">
                Needs you{reason}
              </Badge>
            ) : null}
          </div>
          <div className="flex min-w-0 items-center gap-1">
            {conversation.needs_human ? (
              <Badge tone="danger" size="md" className="@2xl/header:hidden">
                Needs you<span className="sr-only">{reason}</span>
              </Badge>
            ) : null}
            <ReplyWindowChip
              window={conversation.reply_window}
              now={now}
              compact
              className="min-w-0 shrink @xl/header:hidden"
            />
            <p className="min-w-0 flex-1 truncate text-xs text-fg-secondary" data-testid="thread-identity">
              {conversation.contact.username ? `@${conversation.contact.username} · ` : ""}
              <span>
                <PlatformGlyph
                  platform={conversation.platform}
                  className={cn("mr-1 inline-block size-3 align-text-bottom", PLATFORM_GLYPH[conversation.platform])}
                />
                {platform}
              </span>
              {account ? ` · ${account}` : ""}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {assigneeControl}
          {aiControl ?? (
            <Badge tone={paused ? "warning" : "brand"} size="md">
              {paused ? "AI paused" : AI_LABEL[conversation.ai.effective_mode]}
            </Badge>
          )}
          {/* A toggle: pressed (the panel is open) it is the soft Button, like a selected chip. */}
          <IconTooltip label={detailsOpen ? "Hide details" : "Show details"}>
            <Button
              ref={detailsRef}
              variant={detailsOpen ? "soft" : "ghost"}
              size="icon-lg"
              aria-label="Details"
              aria-pressed={detailsOpen}
              onClick={onToggleDetails}
              className="hidden @xs/row:inline-flex"
            >
              <PanelRight aria-hidden />
            </Button>
          </IconTooltip>
          <DropdownMenu
            onOpenChange={(open) => {
              const toggle = detailsRef.current;
              if (open) setDetailsInMenu(!toggle || getComputedStyle(toggle).display === "none");
            }}
          >
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-lg" aria-label="More actions">
                <EllipsisVertical aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {detailsInMenu ? (
                <>
                  <DropdownMenuItem onSelect={onToggleDetails}>Customer details</DropdownMenuItem>
                  <DropdownMenuSeparator />
                </>
              ) : null}
              <DropdownMenuItem onSelect={() => onArchive(!archived)}>{archived ? "Unarchive" : "Archive"}</DropdownMenuItem>
              <DropdownMenuItem onSelect={onMarkUnread}>Mark unread</DropdownMenuItem>
              {conversation.snoozed_until && onUnsnooze ? (
                <DropdownMenuItem onSelect={onUnsnooze}>Unsnooze</DropdownMenuItem>
              ) : !archived && onSnooze ? (
                <DropdownMenuItem onSelect={onSnooze}>Snooze…</DropdownMenuItem>
              ) : null}
              {commerceActions && commerceActions.length > 0 ? (
                <>
                  <DropdownMenuSeparator />
                  {commerceActions.map((action) => (
                    <DropdownMenuItem key={action.key} onSelect={action.onSelect}>
                      {action.label}
                    </DropdownMenuItem>
                  ))}
                </>
              ) : null}
              <DropdownMenuSeparator />
              {conversation.platform === "web" || (conversation.platform === "telegram" && !conversation.contact.username) ? null : (
                <DropdownMenuItem asChild>
                  <a href={platformContactUrl(conversation.platform, conversation.contact)} target="_blank" rel="noreferrer">
                    Open in {platform}
                  </a>
                </DropdownMenuItem>
              )}
              <DropdownMenuItem
                onSelect={() => {
                  void navigator.clipboard
                    ?.writeText(window.location.href)
                    .then(() => toast.success("Link copied"), () => toast.error("Couldn't copy the link"));
                }}
              >
                Copy link
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </header>
  );
}

/**
 * What an icon button does, on hover and on keyboard focus (the Tooltip primitive, UI-ISS-042),
 * where a native `title` showed only on hover. The button keeps its `aria-label`; while the tooltip
 * shows, Radix links it as the button's description. No label: the button alone (a disabled one
 * says why through DisabledReason instead).
 */
function IconTooltip({ label, children }: { label: string | null; children: ReactNode }) {
  if (!label) return children;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="bottom">{label}</TooltipContent>
    </Tooltip>
  );
}
