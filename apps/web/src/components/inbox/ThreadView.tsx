"use client";

import { useQueryClient } from "@tanstack/react-query";
import { CalendarClock } from "lucide-react";
import type { Route } from "next";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { AiModeMenu } from "@/components/ai/AiModeControl";
import { AssigneeMenu } from "@/components/assignment/AssigneeMenu";
import { CreateOrderDialog } from "@/components/orders/CreateOrderDialog";
import { SendProductDialog } from "./SendProductDialog";
import { AnalysisChips } from "@/components/ai/AnalysisChips";
import { DecisionInfo } from "@/components/ai/DecisionInfo";
import { useSuggestionSlot } from "@/components/ai/SuggestionSlot";
import type { KnowledgeUploader } from "@/components/knowledge/SourceSheet";
import { ErrorState } from "@/components/states/ErrorState";
import { NotFoundState } from "@/components/states/NotFoundState";
import { isNotFound } from "@/lib/api/errors";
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
import { Skeleton } from "@/components/ui/skeleton";
import { useAgentHandoff } from "@/lib/agent/handoff";
import {
  isLocalMessage,
  useConversation,
  useConversationScheduled,
  useMarkRead,
  useMessages,
  useReact,
  useSendReply,
  useSocialAccounts,
  type ReplyInput,
} from "@/lib/api/queries";
import type { Conversation, Message } from "@/lib/api/types";
import { sendFailure, type SendFailure } from "@/lib/copy";
import { useDocumentTitle } from "@/lib/document-title";
import { flattenMessages, setPendingSuggestion } from "@/lib/inbox/cache";
import { contactName } from "@/lib/inbox/format";
import { canActOn, canEdit, canUnsend, reactionsFor } from "@/lib/inbox/reactions";
import { useInboxStore } from "@/lib/inbox/store";
import { formatDayTime } from "@/lib/tz";
import { useNow } from "@/lib/use-browser-state";
import { useCurrentWorkspace } from "@/lib/workspace";

import { ChangeSentDialog, type SentChange } from "./ChangeSentDialog";
import { Composer, type Uploader } from "./Composer";
import { useOptionalInboxUi } from "./inbox-context";
import { MessageBubble } from "./MessageBubble";
import { MessageLog } from "./MessageLog";
import { AddressBar, OrderCard, useOrderReply } from "./OrderMessages";
import { SnoozeDialog } from "./SnoozeDialog";
import { TemplatePicker } from "./TemplatePicker";
import { ThreadHeader } from "./ThreadHeader";

/** Marks the conversation read after 1 s of visibility (F-06 step 11); at once when opened. */
const READ_DELAY_MS = 1_000;

function useDocumentVisible(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      document.addEventListener("visibilitychange", onChange);
      return () => document.removeEventListener("visibilitychange", onChange);
    },
    () => document.visibilityState !== "hidden",
    () => true,
  );
}

function compareOldestFirst(a: Message, b: Message): number {
  return new Date(a.occurred_at).getTime() - new Date(b.occurred_at).getTime();
}

/**
 * One conversation (UX-INB-05…07). The page renders it with key={conversationId}; drafts and
 * unsent replies come from the store by conversation id, so nothing from the previous
 * conversation can show (TR-FE-06, FR-INB-02).
 */
export function ThreadView({
  conversationId,
  upload,
  knowledgeUpload,
}: {
  conversationId: string;
  upload?: Uploader;
  /** Tests inject a fake for "Add answer" file sources. */
  knowledgeUpload?: KnowledgeUploader;
}) {
  const workspace = useCurrentWorkspace();
  const wid = workspace.id;
  const conversation = useConversation(wid, conversationId);

  if (conversation.isError) {
    if (isNotFound(conversation.error)) {
      return <NotFoundState thing="conversation" backHref={`/w/${workspace.slug}/inbox` as Route} backLabel="Back to Inbox" />;
    }
    return <ErrorState error={conversation.error} onRetry={() => void conversation.refetch()} />;
  }
  if (!conversation.data) {
    return (
      <div role="status" className="flex h-full flex-col" aria-busy="true" aria-label="Loading conversation">
        <div className="flex h-14 items-center gap-3 border-b border-line bg-panel px-4">
          <Skeleton className="size-8 rounded-full" />
          <Skeleton className="h-3 w-40" />
        </div>
        <div className="flex-1" />
      </div>
    );
  }
  return <Thread conversation={conversation.data} upload={upload} knowledgeUpload={knowledgeUpload} />;
}

function Thread({
  conversation,
  upload,
  knowledgeUpload,
}: {
  conversation: Conversation;
  upload?: Uploader;
  knowledgeUpload?: KnowledgeUploader;
}) {
  const workspace = useCurrentWorkspace();
  const wid = workspace.id;
  const conversationId = conversation.id;
  const ui = useOptionalInboxUi();
  const now = useNow();
  const messages = useMessages(wid, conversationId);
  const accounts = useSocialAccounts(wid);
  const outbox = useInboxStore((state) => state.outbox);
  const queryClient = useQueryClient();
  const [ordering, setOrdering] = useState(false); // GR-32: the Create order dialog
  const [snoozing, setSnoozing] = useState(false); // GR-45: the Snooze dialog
  const [productKind, setProductKind] = useState<"product" | "product_list" | null>(null); // GR-33
  const { send: sendReply, retry, discard } = useSendReply(wid, conversationId);
  const react = useReact(wid, conversationId);
  // GR-42: the message the next reply quotes (Reply on a bubble); any send uses it up.
  const [replyTo, setReplyTo] = useState<Message | null>(null);
  const [change, setChange] = useState<SentChange | null>(null); // C-240: Edit or Unsend
  const pendingSuggestionId = conversation.pending_suggestion?.id ?? null;
  // Any reply retires the pending suggestion: sent as is, edited, or typed instead (F-08).
  const send = useCallback(
    (input: ReplyInput) => {
      sendReply(replyTo ? { ...input, replyTo } : input);
      setReplyTo(null);
      if (pendingSuggestionId) setPendingSuggestion(queryClient, wid, conversationId, null, pendingSuggestionId);
    },
    [sendReply, replyTo, pendingSuggestionId, queryClient, wid, conversationId],
  );
  const searchParams = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  // F-18: the "reply window closing" notification links here with ?schedule=1.
  const [scheduleOpen, setScheduleOpen] = useState(() => searchParams.get("schedule") === "1");
  // FR-AGT-03: an Ask Amplychat action card put the message in the composer and hands over its
  // time; the popover opens with it (also when this conversation is already open).
  const scheduleHandoff = useAgentHandoff((state) => state.schedule[conversationId] ?? null);
  const takeSchedule = useAgentHandoff((state) => state.takeSchedule);
  const [handoffTaken, setHandoffTaken] = useState<string | null>(null);
  const [scheduleAt, setScheduleAt] = useState<string | null>(null);
  // A typed reply is kept: the member is asked before Ask Amplychat's message takes its place.
  const [replaceAsk, setReplaceAsk] = useState<{ text: string; sendAt: string | null } | null>(null);
  const setDraft = useInboxStore((state) => state.setDraft);
  if (scheduleHandoff && scheduleHandoff.nonce !== handoffTaken) {
    setHandoffTaken(scheduleHandoff.nonce);
    if (scheduleHandoff.replaces) {
      setReplaceAsk({ text: scheduleHandoff.text, sendAt: scheduleHandoff.sendAt });
    } else {
      setScheduleAt(scheduleHandoff.sendAt);
      setScheduleOpen(true);
    }
  }
  useEffect(() => {
    if (scheduleHandoff) takeSchedule(conversationId);
  }, [scheduleHandoff, takeSchedule, conversationId]);
  const changeScheduleOpen = useCallback((open: boolean) => {
    setScheduleOpen(open);
    if (!open) setScheduleAt(null); // the prepared time applies to the popover it opened
  }, []);
  useEffect(() => {
    if (searchParams.get("schedule") !== "1") return;
    const rest = new URLSearchParams(searchParams.toString());
    rest.delete("schedule"); // a refresh doesn't reopen it
    const query = rest.toString();
    router.replace(`${pathname}${query ? `?${query}` : ""}` as Route, { scroll: false });
  }, [searchParams, router, pathname]);
  const [templateOpen, setTemplateOpen] = useState(false);

  // Server messages, plus replies still in the outbox (optimistic or failed before reaching the API).
  const all = useMemo(() => {
    const server = flattenMessages(messages.data);
    const confirmed = new Set(server.map((m) => m.client_id).filter(Boolean));
    const local = Object.values(outbox)
      .filter((entry) => entry.conversationId === conversationId && !confirmed.has(entry.clientId))
      .map((entry) => entry.message);
    return local.length ? [...server, ...local].sort(compareOldestFirst) : server;
  }, [messages.data, outbox, conversationId]);

  // The API's value covers history not loaded yet; the loaded messages fill in until it arrives.
  const lastInboundAt = useMemo(() => {
    if (conversation.last_inbound_at) return conversation.last_inbound_at;
    for (let i = all.length - 1; i >= 0; i--) if (all[i].direction === "inbound") return all[i].occurred_at;
    return null;
  }, [all, conversation.last_inbound_at]);

  // Messages that arrive after the thread opened animate in; history does not (§4.2 motion).
  const [openedAt] = useState(() => Date.now());

  useAutoRead(wid, conversation, ui?.manualUnreadId === conversationId);

  const name = contactName(conversation.contact, conversation.platform);
  useDocumentTitle(name);
  const account = accounts.data?.find((a) => a.id === conversation.social_account_id);
  const canAttach = account ? account.capabilities.includes("dm_attachments") : true;
  const handle =
    conversation.platform === "whatsapp"
      ? (conversation.social_account.display_name ?? account?.phone_number)
      : conversation.social_account.username;
  const reconnectHref = `/w/${workspace.slug}/connections` as Route;
  const canSchedule = conversation.reply_window.state === "open" || conversation.reply_window.state === "human_agent";
  const accountStatus = conversation.social_account.status;
  // As the composer decides: replies need an open window and a connected account.
  const live = accountStatus !== "needs_reconnect" && accountStatus !== "disconnected";
  const canReply = canSchedule && live;
  // C-240: Telegram, with the permissions the business gave our bot.
  const editable = canReply && Boolean(account?.capabilities.includes("edit_sent"));
  const unsendable = live && Boolean(account?.capabilities.includes("unsend"));
  // GR-42: reactions go to the customer's messages (Meta's docs only describe those).
  const reactionChoices = reactionsFor(conversation.platform);
  const suggestionUi = useSuggestionSlot({ conversation, messages: all, canReply, onSend: send, upload: knowledgeUpload });
  // C-218: a cart waiting for payment gets the order's own reply, in the AI draft's place.
  const orderReply = useOrderReply({ messages: all, canReply, onSend: send });
  const analysis = conversation.latest_analysis ?? null;

  const failureFor = useCallback(
    (message: Message): SendFailure | null => {
      if (message.status !== "failed") return null;
      if (!message.error) return { message: "This message wasn't sent.", retry: true };
      const local = isLocalMessage(message);
      return sendFailure(
        {
          code: message.error.code,
          message: local && message.error.code === "internal" ? null : message.error.message,
          requestId: local && message.error.code === "internal" ? message.error.message : null,
        },
        { platform: conversation.platform, handle },
      );
    },
    [conversation.platform, handle],
  );

  return (
    <div className="flex h-full min-h-0 flex-col">
      <ThreadHeader
        conversation={conversation}
        now={now}
        backHref={ui?.layout === "phone" ? (`/w/${workspace.slug}/inbox` as Route) : undefined}
        detailsOpen={ui?.detailsOpen ?? false}
        onToggleDetails={() => ui?.toggleDetails()}
        onArchive={(archived) => ui?.archive(conversationId, archived)}
        onMarkUnread={() => ui?.markUnread(conversationId)}
        onSnooze={ui ? () => setSnoozing(true) : undefined}
        onUnsnooze={ui ? () => ui.snooze(conversationId, null) : undefined}
        aiControl={<AiModeMenu conversation={conversation} now={now} />}
        assigneeControl={<AssigneeMenu conversation={conversation} />}
        commerceActions={[
          { key: "create-order", label: "Create order", onSelect: () => setOrdering(true) },
          ...(conversation.platform === "whatsapp"
            ? [
                { key: "send-product", label: "Send product", onSelect: () => setProductKind("product") },
                { key: "send-product-list", label: "Send product list", onSelect: () => setProductKind("product_list") },
              ]
            : []),
        ]}
      />
      <CreateOrderDialog conversationId={conversationId} open={ordering} onOpenChange={setOrdering} />
      <SnoozeDialog
        open={snoozing}
        onOpenChange={setSnoozing}
        now={now}
        timeZone={workspace.timezone}
        onSnooze={(until) => ui?.snooze(conversationId, until)}
      />
      {conversation.platform === "whatsapp" ? (
        <SendProductDialog
          key={productKind ?? "closed"}
          conversationId={conversationId}
          kind={productKind ?? "product"}
          open={productKind !== null}
          onOpenChange={(open) => (open ? undefined : setProductKind(null))}
        />
      ) : null}
      <MessageLog
        messages={all}
        timeZone={workspace.timezone}
        now={now}
        label={`Messages with ${name}`}
        announce={(message) =>
          `New message from ${name}: ${message.text ?? (message.attachments.length > 0 ? "an attachment" : "unsupported format")}`
        }
        loading={messages.isPending}
        hasOlder={messages.hasNextPage}
        loadingOlder={messages.isFetchingNextPage}
        loadOlder={() => void messages.fetchNextPage()}
        renderMessage={(message, row) => (
          <MessageBubble
            message={message}
            platform={conversation.platform}
            timeZone={workspace.timezone}
            contact={{ id: conversation.contact.id, name, pictureUrl: conversation.contact.profile_picture_url }}
            groupEnd={row.groupEnd}
            live={new Date(message.occurred_at).getTime() > openedAt}
            failure={failureFor(message)}
            onRetry={() => void retry(message)}
            onDiscard={isLocalMessage(message) ? () => discard(message) : undefined}
            onChooseTemplate={() => setTemplateOpen(true)}
            reconnectHref={reconnectHref}
            lang={analysis && message.id === analysis.message_id ? analysis.language : undefined}
            aiInfo={message.source === "ai_auto" && !isLocalMessage(message) ? <DecisionInfo messageId={message.id} /> : undefined}
            onReply={canReply && canActOn(message) ? () => setReplyTo(message) : undefined}
            reactionChoices={reactionChoices}
            onReact={
              canReply && message.direction === "inbound" && canActOn(message)
                ? (emoji) => react.mutate({ message, emoji })
                : undefined
            }
            onEdit={editable && canEdit(message) ? () => setChange({ message, action: "edit" }) : undefined}
            onUnsend={unsendable && canUnsend(message) ? () => setChange({ message, action: "unsend" }) : undefined}
            body={
              message.order && message.direction === "inbound" ? (
                <OrderCard orderId={message.order.id} text={message.text ?? null} />
              ) : undefined
            }
            below={
              analysis && message.id === analysis.message_id && message.direction === "inbound" ? (
                <AnalysisChips analysis={analysis} conversationId={conversationId} />
              ) : undefined
            }
          />
        )}
      />
      {messages.isError ? (
        <div className="shrink-0 border-t border-line">
          <ErrorState error={messages.error} onRetry={() => void messages.refetch()} />
        </div>
      ) : null}
      <ScheduledChip conversation={conversation} now={now} onOpen={() => ui?.setTab("scheduled")} />
      <div className="shrink-0 bg-canvas">
        <AddressBar messages={all} />
        {orderReply ?? suggestionUi.slot}
      </div>
      <Composer
        suggestionKeys={orderReply ? null : suggestionUi.keys}
        wid={wid}
        slug={workspace.slug}
        timeZone={workspace.timezone}
        conversation={conversation}
        lastInboundAt={lastInboundAt}
        now={now}
        onSend={send}
        scheduleOpen={scheduleOpen}
        onScheduleOpenChange={changeScheduleOpen}
        scheduleAt={scheduleAt}
        onChooseTemplate={() => setTemplateOpen(true)}
        canAttach={canAttach}
        upload={upload}
        replyTo={replyTo}
        onCancelReply={() => setReplyTo(null)}
      />
      <ChangeSentDialog wid={wid} conversationId={conversationId} customer={name} change={change} onClose={() => setChange(null)} />
      <AlertDialog open={replaceAsk !== null} onOpenChange={(open) => (open ? undefined : setReplaceAsk(null))}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Replace your reply?</AlertDialogTitle>
            <AlertDialogDescription>
              You have a reply typed here. Ask Amplychat prepared a different message. Replace yours with it, or keep
              yours?
            </AlertDialogDescription>
          </AlertDialogHeader>
          {replaceAsk ? (
            <p className="rounded-lg bg-raised px-3 py-2 text-sm break-words whitespace-pre-wrap" data-testid="replace-ask-text">
              {replaceAsk.text}
            </p>
          ) : null}
          <AlertDialogFooter>
            <AlertDialogCancel>Keep my reply</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (!replaceAsk) return;
                setDraft(conversationId, replaceAsk.text);
                setScheduleAt(replaceAsk.sendAt);
                setScheduleOpen(true);
                setReplaceAsk(null);
              }}
            >
              Replace with this
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      {conversation.platform === "whatsapp" ? (
        <TemplatePicker
          wid={wid}
          accountId={conversation.social_account_id}
          open={templateOpen}
          onOpenChange={setTemplateOpen}
          onSend={(template) => send({ template })}
        />
      ) : null}
    </div>
  );
}

/** FR-INB-04: opening marks read; later inbound messages are marked read after 1 s visible. */
function useAutoRead(wid: string, conversation: Conversation, suppressed: boolean) {
  const { mutate: markRead } = useMarkRead(wid);
  const visible = useDocumentVisible();
  const opened = useRef(false);
  const unread = conversation.unread_count;
  const id = conversation.id;

  useEffect(() => {
    if (!visible || unread === 0 || suppressed) return;
    const delay = opened.current ? READ_DELAY_MS : 0;
    const timer = window.setTimeout(() => markRead(id), delay);
    return () => window.clearTimeout(timer);
  }, [visible, unread, suppressed, id, markRead]);

  useEffect(() => {
    opened.current = true;
  }, []);
}

/** F-10: "1 scheduled · Today 18:30" above the composer; opens the Scheduled tab. */
function ScheduledChip({ conversation, now, onOpen }: { conversation: Conversation; now: Date; onOpen: () => void }) {
  const workspace = useCurrentWorkspace();
  const count = conversation.scheduled_count;
  const scheduled = useConversationScheduled(workspace.id, conversation.id, count > 0);
  if (count <= 0) return null;
  const next = scheduled.data?.items
    .filter((s) => s.status === "scheduled")
    .sort((a, b) => new Date(a.send_at).getTime() - new Date(b.send_at).getTime())[0];
  return (
    <div className="shrink-0 bg-canvas px-4 pb-2">
      <Button type="button" variant="soft" size="sm" onClick={onOpen}>
        <CalendarClock aria-hidden />
        {count} scheduled{next ? ` · ${formatDayTime(next.send_at, workspace.timezone, now)}` : ""}
      </Button>
    </div>
  );
}
