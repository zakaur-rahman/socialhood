"use client";

import {
  AlertCircle,
  Check,
  CheckCheck,
  Clock,
  ExternalLink,
  LoaderCircle,
  Megaphone,
  Pencil,
  Reply,
  SmilePlus,
  Sparkles,
  Trash2,
  Zap,
  type LucideIcon,
} from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Message, MessageStatus, Platform, ReactionEmoji, ReplyQuote } from "@/lib/api/types";
import type { SendFailure } from "@/lib/copy";
import { PLATFORM_LABEL } from "@/lib/inbox/format";
import { ourReaction } from "@/lib/inbox/reactions";
import { formatTime } from "@/lib/tz";
import { cn } from "@/lib/utils";

import { AttachmentView } from "./AttachmentView";
import { ContactAvatar } from "./ContactAvatar";
import { SystemNote } from "./DateSeparator";

/** Where a message in a format we can't show can be seen in the platform's own inbox. */
const UNSUPPORTED_LINK: Partial<Record<Platform, string>> = {
  instagram: "https://www.instagram.com/direct/inbox/",
  whatsapp: "https://web.whatsapp.com/",
  facebook: "https://business.facebook.com/latest/inbox/messenger",
  telegram: "https://web.telegram.org/",
  // A website chat has no inbox outside Amplychat, so it has no link.
};

const STATUS: Partial<Record<MessageStatus, { icon: LucideIcon; label: string; className?: string }>> = {
  queued: { icon: Clock, label: "Queued" },
  // The Spinner's icon and rule: it turns only when motion is allowed (DESIGN_SYSTEM §7.4).
  sending: { icon: LoaderCircle, label: "Sending", className: "motion-safe:animate-spin" },
  sent: { icon: Check, label: "Sent" },
  delivered: { icon: CheckCheck, label: "Delivered" },
  read: { icon: CheckCheck, label: "Read", className: "text-fg" },
  failed: { icon: AlertCircle, label: "Failed" },
};

export type BubbleContact = { id: string; name: string; pictureUrl?: string | null };

type Props = {
  message: Message;
  platform: Platform;
  timeZone: string;
  contact: BubbleContact;
  /** Last bubble of a same-side group within 5 minutes: shows the customer's avatar. */
  groupEnd: boolean;
  /** Arrived live (not history): fades in and rises 4 px (§4.2 motion). */
  live?: boolean;
  /** For a failed outbound bubble: the reason and what the user can do. */
  failure?: SendFailure | null;
  onRetry?: () => void;
  onDiscard?: () => void;
  onChooseTemplate?: () => void;
  reconnectHref?: Route;
  /** An AI auto reply's "why" button, in the "Sent by AI" label row (F-09). */
  aiInfo?: ReactNode;
  /** The language the analysis found in a customer message (BCP-47), so a screen reader uses its voice. */
  lang?: string | null;
  /** Under the bubble: the analysis chips of an analysed customer message (FR-AI-02). */
  below?: ReactNode;
  /** In place of the text: a customer's WhatsApp cart as its order card (C-218). */
  body?: ReactNode;
  /** GR-42: quote this message in the composer. */
  onReply?: () => void;
  /** GR-42: the reactions this platform takes, and setting ours (null removes it). */
  reactionChoices?: readonly ReactionEmoji[];
  onReact?: (emoji: ReactionEmoji | null) => void;
  /** C-240: change or take back a message we sent, where the platform allows it. */
  onEdit?: () => void;
  onUnsend?: () => void;
};

/** UX-INB-06: one message, in the variant its direction, source and status call for. */
export function MessageBubble({
  message,
  platform,
  timeZone,
  contact,
  groupEnd,
  live = false,
  failure,
  onRetry,
  onDiscard,
  onChooseTemplate,
  reconnectHref,
  aiInfo,
  lang,
  below,
  body,
  onReply,
  reactionChoices = [],
  onReact,
  onEdit,
  onUnsend,
}: Props) {
  if (message.direction === "system" || message.kind === "system") {
    return <SystemNote>{message.text ?? "Conversation updated"}</SystemNote>;
  }
  const unsent = Boolean(message.deleted_at);
  const outbound = message.direction === "outbound";
  const status = message.status ?? null;
  const failed = outbound && status === "failed";
  const pending = outbound && (status === "queued" || status === "sending");
  const nativeApp = outbound && message.source === "native_app";
  const platformName = PLATFORM_LABEL[platform];
  // Stickers stand on their own, without a bubble; Instagram's heart is stored as its emoji.
  const sticker = message.kind === "sticker" && !failed && !unsent;
  const heart = sticker && message.attachments.length === 0 && Boolean(message.text);

  const bubbleClass = cn(
    "relative max-w-full rounded-2xl px-3 py-2 text-sm leading-relaxed break-words whitespace-pre-wrap",
    sticker && "px-0 py-0",
    !outbound && !sticker && "rounded-bl-md border border-line-subtle bg-field text-fg",
    outbound && "rounded-br-md",
    outbound && !failed && !pending && !nativeApp && !sticker && "bg-brand-strong text-on-brand",
    outbound && nativeApp && !failed && !pending && !sticker && "bg-raised text-fg",
    // Sending: the solid brand fill, no dimming (DESIGN_SYSTEM: no opacity on a container); the
    // spinner in the meta row says it hasn't gone yet.
    pending && !sticker && "bg-brand-strong text-on-brand",
    failed && "bg-danger-fill text-on-brand",
  );
  // On a coloured bubble, labels are on-brand at full strength: white/75 was 3.46:1 at the gradient's light end.
  const metaClass = outbound && !nativeApp && !sticker ? "text-on-brand" : "text-fg-secondary";

  // Written by the AI (an auto reply) or an automation, named under the bubble (C-063, D-07).
  const assisted =
    outbound && message.source === "ai_auto"
      ? "Sent by AI: an auto reply"
      : outbound && message.source === "automation"
        ? message.automation
          ? `Sent by an automation: ${message.automation.name}`
          : "Sent by an automation"
        : outbound && message.source === "broadcast"
          ? "Sent as part of a broadcast"
          : null;
  // D-07: "Sent by AI" for an auto reply; "Automation · {name}" for an automation. The API doesn't say
  // whether an automation step was an AI reply, so "AI" never appears on those.
  const assistedLabel =
    message.source === "ai_auto"
      ? "Sent by AI"
      : message.source === "broadcast"
        ? "Broadcast"
        : message.automation
          ? `Automation · ${message.automation.name}`
          : "Automation";
  const label = nativeApp ? `Sent from ${platformName}` : null;

  const statusInfo = outbound && status ? STATUS[status] : undefined;
  const reactions = message.reactions ?? [];
  const quickReplies = outbound && !unsent ? (message.quick_replies ?? []) : [];
  // White chips on the gradient, failed and sending fills; neutral ones on a native-app bubble.
  const tinted = !nativeApp || failed || pending;
  const actions =
    onReply || onEdit || onUnsend || (onReact && reactionChoices.length > 0) ? (
      <MessageActions
        message={message}
        onReply={onReply}
        choices={onReact ? reactionChoices : []}
        onReact={onReact}
        onEdit={onEdit}
        onUnsend={onUnsend}
      />
    ) : null;

  return (
    <div
      className={cn(
        "group/msg flex items-end gap-2",
        outbound ? "justify-end" : "justify-start",
        live && "motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 motion-safe:duration-normal",
      )}
      data-direction={message.direction}
      data-status={status ?? undefined}
      data-message-id={message.id}
    >
      {outbound ? actions : null}
      {!outbound ? (
        <span className="w-6 shrink-0">
          {groupEnd ? <ContactAvatar id={contact.id} name={contact.name} pictureUrl={contact.pictureUrl} size={24} /> : null}
        </span>
      ) : null}
      <div className={cn("flex max-w-[85%] flex-col md:max-w-[70%]", outbound ? "items-end" : "items-start")}>
        <div className={cn(bubbleClass, reactions.length > 0 && "mb-3")} data-variant={variantName(message)}>
          {label ? <p className="mb-1 text-2xs font-medium text-fg-secondary">{label}</p> : null}
          {message.reply_to ? (
            <QuoteBlock
              quote={message.reply_to}
              author={message.reply_to.direction === "inbound" ? contact.name : "You"}
              onBrand={outbound && !nativeApp && !sticker}
            />
          ) : null}
          {message.kind === "template" && message.template ? (
            <p className={cn("mb-1 text-xs font-medium", metaClass)}>Template · {message.template.name}</p>
          ) : null}
          {message.attachments.length > 0 ? (
            <div className="mb-1 flex flex-col gap-1.5">
              {message.attachments.map((attachment) => (
                <AttachmentView
                  key={attachment.id}
                  attachment={attachment}
                  kind={message.kind}
                  outbound={outbound && !nativeApp}
                  photoAlt={`Photo ${outbound ? "sent to" : "from"} ${contact.name}, ${formatTime(message.occurred_at, timeZone)}`}
                />
              ))}
            </div>
          ) : null}
          {unsent ? (
            <p className="italic text-fg-secondary">Message unsent</p>
          ) : body ? (
            body
          ) : heart ? (
            <p className="text-5xl leading-none" role="img" aria-label="Heart sticker">
              {message.text}
            </p>
          ) : message.kind === "unsupported" ? (
            <div
              className={cn(
                "flex flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-lg border px-3 py-2 text-xs",
                outbound && !nativeApp ? "border-on-brand-line" : "border-line bg-canvas-veil",
              )}
              data-testid="unsupported-card"
            >
              <span className={outbound && !nativeApp ? "text-on-brand" : "text-fg-secondary"}>Unsupported message format</span>
              {UNSUPPORTED_LINK[platform] ? (
                <a
                  href={UNSUPPORTED_LINK[platform]}
                  target="_blank"
                  rel="noreferrer"
                  className={cn(
                    "inline-flex items-center gap-1 font-medium underline-offset-4 hover:underline",
                    outbound && !nativeApp ? "" : "text-brand-fg",
                  )}
                >
                  View in {platformName} <ExternalLink className="size-3" aria-hidden />
                </a>
              ) : null}
            </div>
          ) : message.kind === "location" && !message.text ? (
            <p>Shared a location</p>
          ) : message.text ? (
            <p lang={!outbound && lang ? lang : undefined}>{message.text}</p>
          ) : null}
          {quickReplies.length > 0 ? (
            // Tap first's button (FR-AUT-21): shown as it was offered; the customer taps it in Instagram.
            <ul aria-label="Quick replies" className="mt-2 flex flex-wrap gap-1.5 whitespace-normal">
              {quickReplies.map((reply, index) => (
                <li
                  key={`${reply.title}-${index}`}
                  className={cn(
                    "rounded-full border px-2.5 py-0.5 text-xs font-medium",
                    tinted ? "border-on-brand-line-strong text-on-brand" : "border-line-strong text-fg",
                  )}
                >
                  {reply.title}
                </li>
              ))}
            </ul>
          ) : null}
          {reactions.length > 0 ? (
            <span
              className={cn(
                "absolute -bottom-3 flex gap-0.5 rounded-full border border-line bg-raised px-1.5 py-0.5 text-xs",
                outbound ? "right-2" : "left-2",
              )}
              role="img"
              aria-label={`Reactions: ${reactions.map((r) => r.emoji).join(" ")}`}
            >
              {reactions.map((reaction, i) => (
                <span key={`${reaction.emoji}-${i}`} aria-hidden>
                  {reaction.emoji}
                </span>
              ))}
            </span>
          ) : null}
        </div>
        {/* Under the bubble (C-063): time, delivery ticks, and who wrote an AI or automation message. */}
        <p className="mt-1 flex items-center gap-1 px-1 text-2xs text-fg-secondary tabular-nums" data-testid="message-meta">
          {message.edited_at && !unsent ? <span>Edited ·</span> : null}
          <time dateTime={message.occurred_at}>{formatTime(message.occurred_at, timeZone)}</time>
          {statusInfo ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span role="img" aria-label={statusInfo.label} className="inline-flex">
                  <statusInfo.icon className={cn("size-3.5", statusInfo.className)} aria-hidden />
                </span>
              </TooltipTrigger>
              <TooltipContent>{statusInfo.label}</TooltipContent>
            </Tooltip>
          ) : null}
          {assisted ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="ml-1 inline-flex min-w-0 items-center gap-0.5 font-medium text-brand-fg">
                  {message.source === "automation" ? (
                    <Zap className="size-3" aria-hidden />
                  ) : message.source === "broadcast" ? (
                    <Megaphone className="size-3" aria-hidden />
                  ) : (
                    <Sparkles className="size-3" aria-hidden />
                  )}
                  <span className="truncate">{assistedLabel}</span>
                </span>
              </TooltipTrigger>
              <TooltipContent>{assisted}</TooltipContent>
            </Tooltip>
          ) : null}
          {message.source === "ai_auto" && aiInfo ? aiInfo : null}
        </p>
        {failed && failure ? (
          <div className="mt-1 flex max-w-full flex-col items-end gap-1" role="alert">
            <p className="text-right text-xs text-danger-fg">{failure.message}</p>
            <div className="flex flex-wrap justify-end gap-1">
              {failure.retry && onRetry ? (
                <Button variant="ghost" size="xs" onClick={onRetry}>
                  Retry
                </Button>
              ) : null}
              {failure.chooseTemplate && onChooseTemplate ? (
                <Button variant="ghost" size="xs" onClick={onChooseTemplate}>
                  Choose template
                </Button>
              ) : null}
              {failure.reconnect && reconnectHref ? (
                <Button variant="ghost" size="xs" asChild>
                  <Link href={reconnectHref}>Reconnect</Link>
                </Button>
              ) : null}
              {message.text ? (
                <Button
                  variant="ghost"
                  size="xs"
                  onClick={() =>
                    void navigator.clipboard
                      ?.writeText(message.text ?? "")
                      .then(() => toast.success("Text copied"), () => toast.error("Couldn't copy the text"))
                  }
                >
                  Copy text
                </Button>
              ) : null}
              {onDiscard ? (
                <Button variant="ghost" size="xs" onClick={onDiscard}>
                  Discard
                </Button>
              ) : null}
            </div>
          </div>
        ) : null}
        {below}
      </div>
      {!outbound ? actions : null}
    </div>
  );
}

/** GR-42: the quoted message, above the text. It scrolls to that message when it is loaded. */
function QuoteBlock({ quote, author, onBrand }: { quote: ReplyQuote; author: string; onBrand: boolean }) {
  const jump = () => {
    const target = document.querySelector<HTMLElement>(`[data-message-id="${quote.id}"]`);
    target?.scrollIntoView({ block: "center", behavior: "smooth" });
  };
  return (
    <button
      type="button"
      onClick={jump}
      className={cn(
        "mb-1.5 block w-full min-w-0 rounded-lg border-l-2 px-2 py-1 text-left text-xs whitespace-normal",
        onBrand ? "border-on-brand-line-strong text-on-brand" : "border-brand bg-raised text-fg-secondary",
      )}
      aria-label={`Show the quoted message from ${author}: ${quote.text_preview}`}
      data-testid="reply-quote"
    >
      <span className="block font-medium">{author}</span>
      <span className="line-clamp-2">{quote.text_preview}</span>
    </button>
  );
}

/**
 * GR-42: Reply and React beside the bubble; C-240: Edit and Unsend on our own. Shown on hover or keyboard focus; always on touch
 * screens, which have no hover.
 */
function MessageActions({
  message,
  onReply,
  choices,
  onReact,
  onEdit,
  onUnsend,
}: {
  message: Message;
  onReply?: () => void;
  choices: readonly ReactionEmoji[];
  onReact?: (emoji: ReactionEmoji | null) => void;
  onEdit?: () => void;
  onUnsend?: () => void;
}) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const mine = ourReaction(message);
  const toggle = (emoji: ReactionEmoji) => {
    setPickerOpen(false);
    onReact?.(mine === emoji ? null : emoji);
  };
  return (
    <div
      className="flex shrink-0 items-center self-center motion-safe:transition-opacity pointer-fine:opacity-0 pointer-fine:group-hover/msg:opacity-100 pointer-fine:focus-within:opacity-100 pointer-fine:has-[[data-state=open]]:opacity-100"
      data-testid="message-actions"
    >
      {onUnsend ? (
        <Button type="button" variant="ghost" size="icon-xs" className="text-fg-secondary" aria-label="Unsend" onClick={onUnsend}>
          <Trash2 aria-hidden />
        </Button>
      ) : null}
      {onEdit ? (
        <Button type="button" variant="ghost" size="icon-xs" className="text-fg-secondary" aria-label="Edit" onClick={onEdit}>
          <Pencil aria-hidden />
        </Button>
      ) : null}
      {onReply ? (
        <Button type="button" variant="ghost" size="icon-xs" className="text-fg-secondary" aria-label="Reply" onClick={onReply}>
          <Reply aria-hidden />
        </Button>
      ) : null}
      {choices.length === 1 ? (
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={mine === choices[0] ? `Remove your ${choices[0]} reaction` : `React with ${choices[0]}`}
          aria-pressed={mine === choices[0]}
          onClick={() => toggle(choices[0])}
        >
          <span aria-hidden>{choices[0]}</span>
        </Button>
      ) : choices.length > 1 ? (
        <Popover open={pickerOpen} onOpenChange={setPickerOpen}>
          <PopoverTrigger asChild>
            <Button type="button" variant="ghost" size="icon-xs" className="text-fg-secondary" aria-label="React">
              <SmilePlus aria-hidden />
            </Button>
          </PopoverTrigger>
          <PopoverContent side="top" className="w-auto flex-row gap-0.5 p-1" aria-label="Reactions">
            {choices.map((emoji) => (
              <Button
                key={emoji}
                type="button"
                variant={mine === emoji ? "soft" : "ghost"}
                size="icon"
                className="text-lg"
                aria-label={mine === emoji ? `Remove your ${emoji} reaction` : `React with ${emoji}`}
                aria-pressed={mine === emoji}
                onClick={() => toggle(emoji)}
              >
                <span aria-hidden>{emoji}</span>
              </Button>
            ))}
          </PopoverContent>
        </Popover>
      ) : null}
    </div>
  );
}

function variantName(message: Message): string {
  if (message.direction === "inbound") return "customer";
  if (message.status === "failed") return "failed";
  if (message.status === "queued" || message.status === "sending") return "sending";
  if (message.source === "native_app") return "native_app";
  if (message.source === "ai_auto") return "ai_auto";
  if (message.source === "automation") return "automation";
  if (message.source === "broadcast") return "automation"; // GR-23: styled like the other sends we write
  return "human";
}
