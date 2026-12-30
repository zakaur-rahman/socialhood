/** UI copy from §4.7 (UX-COPY-01). Plain, specific, no apologies. */
import { ApiError } from "@/lib/api/errors";
import type { Platform } from "@/lib/api/types";
import { SITE_NAME } from "@/lib/marketing/site";

export const SUPPORT_EMAIL = "support@amplychat.com";

export function errorMessage(error: unknown): string {
  const apiError = error instanceof ApiError ? error : null;
  // "Offline" only when the browser says so; a failed request on a working connection means our
  // side couldn't be reached (a deploy, the API down), which "offline" would wrongly blame on them.
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return "You're offline. Reconnect and try again.";
  }
  if (apiError?.code === "network") {
    return `We couldn't reach ${SITE_NAME}. Try again in a moment. If it keeps happening, email ${SUPPORT_EMAIL}.`;
  }
  if (apiError && apiError.status >= 400 && apiError.status < 500) {
    // A refusal names its reason in `detail` or, for validation, per field: never "our side".
    const reason = apiError.detail ?? apiError.errors[0]?.message;
    if (reason) return reason;
  }
  const code = apiError?.requestId ? ` with code ${apiError.requestId}` : "";
  return `Something went wrong on our side. Try again. If it keeps happening, email ${SUPPORT_EMAIL}${code}.`;
}

export const emptyStates = {
  notifications: {
    title: "No notifications",
    body: "We'll tell you when something needs your attention.",
  },
  connections: {
    title: "Connect an account",
    body: "Messages from Instagram, Facebook, WhatsApp and Telegram will appear here.",
  },
  inboxNoConversations: {
    title: "No conversations yet",
    body: "New messages appear here as they arrive.",
  },
  inboxNothingSelected: {
    title: "Pick a conversation",
    body: "Choose someone on the left to start replying.",
  },
  scheduled: {
    title: "No scheduled messages",
    body: "Schedule a reply from any conversation's composer.",
  },
  automations: {
    title: "Reply automatically",
    body: 'Send a DM when someone writes or comments a keyword like "price" or "link". Start from a template in a minute.',
  },
  automationsFiltered: {
    title: "No automations match",
    body: "Try another search or clear the filters.",
  },
  storyMentions: {
    title: "No story mentions yet",
    body: "When someone mentions you in their story, they show up here.",
  },
  entryLinks: {
    title: "No entry links yet",
    body: "Make a link or QR code that opens a chat with you and starts an automation. Put it in your bio, on a flyer or in a shop window.",
  },
  automationRuns: {
    title: "No runs yet",
    body: "Each time this automation answers someone, it shows here.",
  },
  knowledge: {
    title: "Teach the AI your business",
    body: "Add prices, shipping and FAQs so suggested replies are accurate.",
  },
  knowledgeGaps: {
    title: "No unanswered questions",
    body: "When customers ask something your knowledge doesn't cover, it shows up here.",
  },
  comments: {
    title: "No posts yet",
    body: "Your Instagram posts and their comments appear here after you connect.",
  },
  schedule: {
    title: "Plan your posts",
    body: "Drag drafts onto the calendar, or set posting times and add posts to your queue.",
  },
} as const;

/**
 * UI-064: automations answer comments and DMs on Instagram and Facebook (GR-29); said first when
 * the workspace has neither.
 */
export const instagramOnly = {
  title: "Automations work on Instagram and Facebook",
  body: "They reply to comments and DMs on Instagram and on Facebook Pages, and WhatsApp isn't supported yet. Connect an Instagram account or a Facebook Page to create one.",
  action: "Connect an account",
  ask: "Ask an owner or admin to connect an account.",
} as const;

/** "All caught up" when a view or search has no results (§4.7). */
export function inboxFilterEmpty(what: string): { title: string; body: string } {
  return { title: "All caught up", body: `Nothing matches "${what}" right now.` };
}

/** The Scheduled tab with a platform chosen and nothing scheduled there (UI-052). */
export function scheduledPlatformEmpty(platformLabel: string): { title: string; body: string } {
  return { title: "No scheduled messages", body: `Nothing is scheduled on ${platformLabel}. Choose All to see the rest.` };
}

// ---- sending (§4.7 error codes, F-07)

type SendContext = {
  platform: Platform;
  /** @username on Instagram and Facebook; the display name or number on WhatsApp; the widget's name on the website. */
  handle?: string | null;
};

export type SendFailure = {
  message: string;
  /** Retry makes sense for this failure (§4.7 "Action"). */
  retry: boolean;
  /** Reconnect the account first. */
  reconnect?: boolean;
  /** WhatsApp outside the window: send a template instead. */
  chooseTemplate?: boolean;
};

const PLATFORM_NAME = {
  instagram: "Instagram",
  whatsapp: "WhatsApp",
  facebook: "Facebook",
  web: "The website chat",
  youtube: "YouTube",
  telegram: "Telegram",
} as const;

/**
 * The reason under a failed bubble, from the message's error code (message.error) or the
 * send request's ApiError. Unknown codes fall back to the platform's own message.
 */
export function sendFailure(
  error: { code: string; message?: string | null; requestId?: string | null },
  context: SendContext,
): SendFailure {
  const name = PLATFORM_NAME[context.platform];
  const handle = context.handle ? (context.platform === "whatsapp" ? context.handle : `@${context.handle}`) : "This account";
  const detail = error.message?.trim();
  switch (error.code) {
    case "network":
    case "offline":
      return { message: "You're offline. Reconnect to send messages.", retry: true };
    case "reply_window_closed":
      return context.platform === "whatsapp"
        ? {
            message:
              "WhatsApp allows free-form replies for 24 hours after the customer's last message. Send an approved template instead.",
            retry: false,
            chooseTemplate: true,
          }
        : { message: `${name} allows replies for 24 hours after the customer's last message.`, retry: false };
    case "account_needs_reconnect":
      return { message: `${handle} needs reconnecting before you can send from it.`, retry: false, reconnect: true };
    case "capability_unavailable":
      return detail && /permission/i.test(detail)
        ? {
            message: `${handle} didn't give Amplychat permission for this. Reconnect to allow it.`,
            retry: false,
            reconnect: true,
          }
        : { message: `${name} doesn't support this.`, retry: false };
    case "recipient_unavailable":
      return { message: "This person can't receive messages right now.", retry: false };
    case "platform_rate_limited":
      return { message: `${name} is limiting messages from this account. Try again in a few minutes.`, retry: true };
    case "platform_unavailable":
      return { message: `${name} didn't respond.`, retry: true };
    case "platform_rejected": {
      // A failed send stored by the server already carries the whole sentence.
      const prefix = `${name} rejected this`;
      if (detail?.startsWith(prefix)) return { message: detail, retry: false };
      return { message: detail ? `${prefix}: ${detail}` : `${prefix}.`, retry: false };
    }
    case "delivery_unknown":
      return {
        message: `We couldn't confirm this was delivered. Check the chat in ${name} before retrying.`,
        retry: true,
      };
    case "internal": {
      const code = error.requestId ? ` with code ${error.requestId}` : "";
      return {
        message: `Something went wrong on our side. Try again. If it keeps happening, email ${SUPPORT_EMAIL}${code}.`,
        retry: true,
      };
    }
    default:
      // quota_exceeded, entitlement_required, unsupported_media, validation_error: the API's detail
      // already names the limit or field.
      return { message: detail || `${name} didn't accept this message.`, retry: false };
  }
}

/** Composer notices for reply-window states (F-07, UX-INB-07). */
export const composerCopy = {
  humanAgent: (closesIn: string) => `Replying with Human Agent tag. Window closes in ${closesIn}.`,
  closed: (name: string, lastMessage: string | null) =>
    `You can reply after ${name} messages again.${lastMessage ? ` Last message ${lastMessage}.` : ""}`,
  templateOnly: "The 24-hour window has closed. Send an approved template to restart the conversation.",
  needsReconnect: (handle: string) => `${handle} needs reconnecting before you can send from it.`,
  disconnected: (handle: string) => `${handle} is disconnected. Reconnect it to reply.`,
} as const;

/** F-04: Embedded Signup finished and the API stored the number. */
export function whatsappConnected(displayName: string | null | undefined, number: string | null | undefined): string {
  if (displayName && number) return `WhatsApp connected: ${displayName} (${number})`;
  return `WhatsApp connected: ${displayName ?? number ?? "your number"}`;
}

/**
 * F-04: the Embedded Signup completion's refusals. Meta's popup can finish without naming a
 * number (FINISH_ONLY_WABA), and its test numbers can't be connected this way at all.
 */
const WHATSAPP_CONNECT_COPY = {
  account_in_use: "This account is connected to another Amplychat workspace. Disconnect it there first.",
  wa_choose_business_account:
    "Meta didn't say which WhatsApp Business Account to connect. Connect again and choose one in Meta's popup.",
  wa_no_phone_number:
    "This WhatsApp Business Account has no phone number yet. Add and verify one in Meta's popup or in WhatsApp Manager, then connect again. Meta's test numbers can't be connected this way; use a number your business owns.",
  wa_choose_number:
    "This WhatsApp Business Account has more than one number. Connect again and pick the one to use in Meta's popup.",
} as const;
export const WHATSAPP_CONNECT_ERRORS = Object.keys(WHATSAPP_CONNECT_COPY) as (keyof typeof WHATSAPP_CONNECT_COPY)[];

export function whatsappConnectError(code: string | undefined): string | null {
  return code && Object.hasOwn(WHATSAPP_CONNECT_COPY, code)
    ? WHATSAPP_CONNECT_COPY[code as keyof typeof WHATSAPP_CONNECT_COPY]
    : null;
}

// ---- connecting accounts (F-03, §4.7)

export type ConnectResult =
  | { kind: "success"; message: string }
  | { kind: "error"; message: string; retry: boolean };

/** Codes the OAuth callback puts in ?error=, and the complete call's codes (F-03 edge cases). */
export const CONNECT_ERRORS = [
  "access_denied",
  "state_invalid",
  "ig_not_professional",
  "account_in_use",
  "connect_failed",
  "quota_exceeded",
] as const;
export type ConnectError = (typeof CONNECT_ERRORS)[number];

const pluralRules = new Intl.PluralRules("en");
/** The word for a count: `plural(n, "like", "likes")`. */
export const plural = (n: number, one: string, other: string) => (pluralRules.select(n) === "one" ? one : other);

function withCount(count: number, one: string, many: string): string {
  return `${count} ${plural(count, one, many)}`;
}

export function instagramConnected(username?: string | null): ConnectResult {
  return { kind: "success", message: username ? `Instagram connected: @${username}` : "Instagram connected" };
}

/** GR-29: Pages were connected from Facebook Login's list. */
export function facebookConnected(names: string[]): string {
  if (names.length === 1) return `Facebook connected: ${names[0]}`;
  return `${names.length} Facebook Pages connected: ${names.join(", ")}`;
}

/**
 * GR-29: why the list of Pages didn't load. The nonce lives 10 minutes (404 after) and belongs to
 * the member who started the connect (403, X-1); anything else is Facebook not answering.
 */
export function facebookListError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 404) return "That connection link expired. Close this and connect Facebook again.";
    if (error.status === 403) {
      return "This Facebook connection was started by someone else, so it wasn't added. To connect your own Pages, use Connect Facebook.";
    }
    if (error.status === 422 && error.detail) return error.detail;
  }
  return "Facebook didn't respond. Close this and connect Facebook again.";
}

/** YouTube: the channel was connected from Google's list. */
export function youtubeConnected(name: string): string {
  return `YouTube connected: ${name}`;
}

/** Why the channel list didn't load: the nonce lives 10 minutes (404) and belongs to the member who started the connect (403). */
export function youtubeListError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 404) return "That connection link expired. Close this and connect YouTube again.";
    if (error.status === 403) {
      return "This YouTube connection was started by someone else, so it wasn't added. To connect your own channel, use Add account.";
    }
    if (error.status === 422 && error.detail) return error.detail;
  }
  return "YouTube didn't respond. Close this and connect YouTube again.";
}

/** C-195 Phase 2: scheduling YouTube videos and Shorts. */
export const youtubeCopy = {
  directRoute: "Posting to YouTube only: the video goes straight from your computer to YouTube. It never passes through Amplychat.",
  libraryRoute: "Posting to YouTube only: the video is in your media library and goes to YouTube when the post is published.",
  mediaRoute: "Posting to several platforms: the video is stored once and sent to each.",
  addToTray:
    "This video is already uploaded to YouTube. To post it to Instagram or Facebook too, add the same file to the media tray. Nothing is moved for you.",
  kidsHelp: "YouTube asks every channel this. Made for kids means it's aimed at children, not just that children might watch it.",
  aiHelp:
    "Yes if it shows realistic people, places or events that were made or changed with AI. Ordinary edits like cuts, colour, filters or captions don't count.",
  shortHint: "Shorts are vertical or square and up to 3 minutes.",
  removedFromChannel: "The video will also be removed from your YouTube channel.",
  stillOnYouTube: "It stays on YouTube; only the Schedule copy is removed.",
  noPublishNow: "The video is already on YouTube, set to go live at its time. Change the time and Update schedule.",
  publishing: "Uploaded to YouTube. It goes live once YouTube has processed it.",
  leaveWarning: "The video is still uploading to YouTube. If you leave now, the upload stops.",
  scheduled: (when: string) => `Scheduled on YouTube for ${when}.`,
  thumbnailNote: "YouTube shows custom thumbnails only for verified channels. A JPG or PNG up to 2 MB; 1280 × 720 (16:9) fits best.",
  thumbnailRemove: "Removing it here doesn't take it off a video already on YouTube: YouTube's own thumbnail can only be brought back in YouTube Studio.",
  thumbnailSet: "Set on YouTube.",
} as const;

/** What a YouTube target is doing, as the composer and Schedule say it. */
export function youtubeStateLabel(state: string, percent?: number | null): string {
  switch (state) {
    case "waiting_for_file":
      return "Waiting for the file";
    case "uploading":
      return percent == null ? "Uploading" : `Uploading ${percent}%`;
    case "processing":
      return "Processing on YouTube";
    case "scheduled":
      return "Scheduled on YouTube";
    case "published":
      return "Published";
    default:
      return "Failed";
  }
}

/** The toast for the ?connected= / ?error= the callback redirected with, or null for none. */
export function connectResult(params: URLSearchParams, username?: string | null): ConnectResult | null {
  if (params.get("connected") === "instagram") return instagramConnected(username);
  const error = params.get("error");
  if (!error) return null;
  return connectErrorResult(error, params.get("limit"));
}

/**
 * The toast for a failed POST …/instagram/complete (X-1), or null when the upgrade dialog already
 * explains it (a 402 opens it by itself).
 */
export function completeConnectResult(error: unknown): ConnectResult | null {
  if (!(error instanceof ApiError)) return connectErrorResult("connect_failed");
  if (error.status === 402) return null;
  if (error.status === 404) return connectErrorResult("state_invalid");
  if (error.status === 403) return connectErrorResult("not_yours");
  return connectErrorResult(error.code);
}

function connectErrorResult(error: string, limitParam?: string | null): ConnectResult {
  switch (error as ConnectError | "not_yours") {
    case "access_denied":
      return { kind: "error", message: "Connection cancelled", retry: false };
    case "state_invalid":
      return { kind: "error", message: "That connection link expired.", retry: true };
    case "not_yours":
      // X-1: the member who started this connect isn't the one signed in here (a shared link).
      return {
        kind: "error",
        message:
          "This Instagram connection was started by someone else, so it wasn't added. To connect your own account, use Connect Instagram.",
        retry: false,
      };
    case "ig_not_professional":
      return {
        kind: "error",
        message:
          "Only Instagram business and creator accounts can connect. Switch the account type in the Instagram app, then try again.",
        retry: true,
      };
    case "account_in_use":
      return {
        kind: "error",
        message: "This account is connected to another Amplychat workspace. Disconnect it there first.",
        retry: false,
      };
    case "quota_exceeded": {
      const limit = Number(limitParam);
      return {
        kind: "error",
        message: Number.isFinite(limit) && limit > 0
          ? `Your plan includes ${withCount(limit, "Instagram account", "Instagram accounts")}.`
          : "Your plan's Instagram account limit is reached.",
        retry: false,
      };
    }
    case "connect_failed":
    default:
      return { kind: "error", message: "Instagram didn't respond. Try again.", retry: true };
  }
}

export const accountStatusLabel = {
  active: "Connected",
  needs_reconnect: "Needs reconnecting",
  error: "Error",
  disconnected: "Disconnected",
} as const;

export function reconnectBanner(username: string | null | undefined): string {
  return username
    ? `Reconnect @${username} to keep receiving messages`
    : "Reconnect your Instagram account to keep receiving messages";
}

export function greeting(now: Date, firstName?: string | null): string {
  const hour = now.getHours();
  const part = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  return firstName ? `${part}, ${firstName}` : part;
}

// ---- AI and knowledge (P5, §4.7)

const count = new Intl.NumberFormat("en-US");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A calendar date from the API ("2026-10-01") as "1 Oct", with the year when it isn't this one. */
export function shortDate(value: string, now: Date = new Date()): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!match) return value;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const label = `${day} ${MONTHS[month - 1]}`;
  return year === now.getFullYear() ? label : `${label} ${year}`;
}

/** quota_exceeded for AI credits (FR-AI-05). */
export function aiCreditsExhausted(limit: number, resetsOn: string | null | undefined, now?: Date): string {
  const reset = resetsOn ? ` They reset on ${shortDate(resetsOn, now)}.` : "";
  return `You've used all ${count.format(limit)} AI credits for this month.${reset}`;
}

/** quota_exceeded for knowledge (F-14). */
export function knowledgeLimitReached(limit: number | null | undefined): string {
  return limit ? `Your plan includes ${count.format(limit)} characters of knowledge.` : "Your plan's knowledge limit is reached.";
}

export const aiCopy = {
  autoIsPro: "Auto mode is part of Creator and Business.",
  businessDescriptionHint: "Two or three sentences about what you sell and who buys it.",
  notInKnowledge: "Not in your knowledge",
  drafting: "Drafting a reply…",
} as const;

// ---- billing (P8: F-15, UX-SCR-07, FR-BIL-02…06, §4.7 402 codes)

export type PlanName = "free" | "pro" | "max" | "agency";
export type PaidPlan = Exclude<PlanName, "free">;
export type BillingPeriod = "month" | "six_month";

/** C-172, C-174: the stored plan keys; pro is shown as Creator and max as Business. */
export const PLAN_NAME: Record<PlanName, string> = { free: "Free", pro: "Creator", max: "Business", agency: "Agency" };

/**
 * C-172, C-173: what the paid plans will cost, shown only while billing is off (the real price from
 * the API replaces it once it is on) so a visitor, and Dodo's reviewer, can see what customers will
 * pay. Never used in structured data (JSON-LD offers) while the plans aren't on sale. Whole US dollars.
 */
export const PLANNED_PRICE_USD: Record<PaidPlan, Record<BillingPeriod, number>> = {
  pro: { month: 15, six_month: 81 },
  max: { month: 30, six_month: 153 },
  agency: { month: 70, six_month: 315 },
};

/** C-172: Dodo adds tax at checkout (prices are tax exclusive), so a listed price says so. */
export const PRICE_TAX_NOTE = "Prices are in US dollars. Tax is added at checkout where it applies.";

/** "$15 a month when we launch" */
export function plannedPriceLabel(plan: PaidPlan): string {
  return `$${PLANNED_PRICE_USD[plan].month} a month when we launch`;
}

/** "$15": the planned price alone, for a card's big number. */
export function plannedAmount(plan: PaidPlan): string {
  return `$${PLANNED_PRICE_USD[plan].month}`;
}

/** A planned price in the API's shape, so it formats like a real one (whole US dollars). */
export function plannedPrice(plan: PaidPlan, period: BillingPeriod): { amount_minor: number; currency: string } {
  return { amount_minor: PLANNED_PRICE_USD[plan][period] * 100, currency: "USD" };
}

/**
 * C-174: what Agency says while its monthly product isn't set: "Coming soon" and a Contact us link. Its
 * price and lines come from the plan data like the others. Nothing about uptime guarantees, dedicated
 * support or SSO is promised.
 */
export const AGENCY = {
  note: "Not on sale yet. Contact us if you're interested.",
  cta: "Contact us",
  href: `mailto:${SUPPORT_EMAIL}`,
} as const;

/** C-173: the quiet line under the plans. */
export const NEED_MORE = { text: "Need more?", cta: "Contact us", href: `mailto:${SUPPORT_EMAIL}` } as const;

function counted(n: number, one: string, many: string): string {
  return `${count.format(n)} ${n === 1 ? one : many}`;
}

type LimitCopy = {
  /** The upgrade dialog's title when this limit is reached (quota_exceeded). */
  limitTitle: string;
  /** What a limit of n includes: "3 active automations". */
  includes: (n: number) => string;
  /** What a plan without a limit has no limit on: "active automations". */
  unlimited: string;
};

/** Copy for each §1.7 entitlement with a number (C-049: a 402 carries its key and limit). */
const LIMIT_COPY: Record<string, LimitCopy> = {
  active_automations: {
    limitTitle: "Automation limit reached",
    includes: (n) => counted(n, "active automation", "active automations"),
    unlimited: "active automations",
  },
  widget_sites: {
    limitTitle: "Website limit reached",
    includes: (n) => counted(n, "website", "websites"),
    unlimited: "websites",
  },
  accounts_per_platform: {
    limitTitle: "Account limit reached",
    includes: (n) => `${counted(n, "WhatsApp number", "WhatsApp numbers")}, ${counted(n, "Facebook Page", "Facebook Pages")} and ${counted(n, "Telegram account", "Telegram accounts")}`,
    unlimited: "connected accounts",
  },
  instagram_accounts: {
    limitTitle: "Account limit reached",
    includes: (n) => counted(n, "Instagram account", "Instagram accounts"),
    unlimited: "Instagram accounts",
  },
  channels_total: {
    limitTitle: "Channel limit reached",
    includes: (n) => `any ${count.format(n)} of Instagram, Facebook, Telegram or web chat`,
    unlimited: "channels",
  },
  knowledge_characters: {
    limitTitle: "Knowledge limit reached",
    includes: (n) => `${count.format(n)} characters of knowledge`,
    unlimited: "knowledge",
  },
  scheduled_posts_monthly: {
    limitTitle: "Scheduled post limit reached",
    includes: (n) => `${counted(n, "scheduled post", "scheduled posts")} a month`,
    unlimited: "scheduled posts",
  },
  pending_scheduled_messages: {
    limitTitle: "Scheduled message limit reached",
    includes: (n) => `${counted(n, "scheduled message", "scheduled messages")} waiting to send`,
    unlimited: "scheduled messages",
  },
  contact_fields: {
    limitTitle: "Contact field limit reached",
    includes: (n) => counted(n, "custom contact field", "custom contact fields"),
    unlimited: "custom contact fields",
  },
  webhook_endpoints: {
    limitTitle: "Webhook endpoint limit reached",
    includes: (n) => counted(n, "webhook endpoint", "webhook endpoints"),
    unlimited: "webhook endpoints",
  },
  flow_steps: {
    limitTitle: "Flow step limit reached",
    includes: (n) => `${counted(n, "step", "steps")} in a flow`,
    unlimited: "steps in a flow",
  },
  members: {
    limitTitle: "Member limit reached",
    includes: (n) => counted(n, "member", "members"),
    unlimited: "members",
  },
  ai_credits_monthly: {
    limitTitle: "AI credits used up",
    includes: (n) => `${count.format(n)} AI credits a month`,
    unlimited: "AI credits",
  },
  comment_intelligence_posts: {
    limitTitle: "Comment analysis limit reached",
    includes: (n) => `comment analysis on the ${counted(n, "most recent post", "most recent posts")}`,
    unlimited: "comment analysis",
  },
  catalogue_products: {
    limitTitle: "Product limit reached",
    includes: (n) => counted(n, "product", "products"),
    unlimited: "products",
  },
  catalogue_import_rows: {
    limitTitle: "Import size limit reached",
    includes: (n) => `${counted(n, "row", "rows")} in one import`,
    unlimited: "rows in one import",
  },
  orders_monthly: {
    limitTitle: "Order limit reached",
    includes: (n) => `${counted(n, "order", "orders")} a month`,
    unlimited: "orders a month",
  },
  message_history_days: {
    limitTitle: "Message history limit reached",
    includes: (n) => `${counted(n, "day", "days")} of message history`,
    unlimited: "message history",
  },
};

/** Features a plan has or lacks (entitlement_required, §4.7 "{Feature} is part of {plans}."). */
const FEATURE_COPY: Record<string, { feature: string; plans: string; body: string; target: "pro" | "max" }> = {
  ai_modes: {
    feature: "Auto mode",
    plans: "Creator and Business",
    target: "pro",
    body: "On Creator and Business, the AI can answer customers on its own when it's confident and the answer is in your knowledge.",
  },
  ai_reply_automations: {
    feature: "AI replies in automations",
    plans: "Creator and Business",
    target: "pro",
    body: "On Creator and Business, an automation can answer with AI from your knowledge instead of a fixed message.",
  },
  sheets_sync: {
    feature: "Google Sheets sync",
    plans: "Creator and Business",
    target: "pro",
    body: "On Creator and Business, every lead you capture is added to a Google Sheet as a new row.",
  },
  public_api: {
    feature: "Public API access",
    plans: "Business and Agency",
    target: "max",
    body: "On Business and Agency, connect your own tools with the public API, and use the Amplychat app in Zapier.",
  },
  commerce: {
    feature: "The product catalogue",
    plans: "Creator and Business",
    target: "pro",
    body: "On Creator and Business, add products with prices and stock, import them from a CSV file or Shopify, and let the AI answer product questions.",
  },
  widget_remove_branding: {
    feature: "Hiding \"Powered by Amplychat\"",
    plans: "Creator and Business",
    target: "pro",
    body: "On Creator and Business, you can turn off the \"Powered by Amplychat\" link in your website chat.",
  },
  whatsapp: {
    feature: "WhatsApp",
    plans: "Creator and Business",
    target: "pro",
    body: "Free includes Instagram, Facebook, Telegram and web chat. Creator and Business add WhatsApp.",
  },
};

/**
 * The plan an upgrade for this 402 should offer: Business for what only Business has (C-172), else
 * Creator. Someone on Creator is offered Business, and so is anyone short of websites: Creator has
 * the same one site as Free (C-185).
 */
export function upgradeTarget(entitlement: string | null | undefined, plan?: PlanName | null): "pro" | "max" {
  if (plan === "pro" || entitlement === "widget_sites") return "max";
  return (entitlement && FEATURE_COPY[entitlement]?.target) || "pro";
}

/** What a limit of n on this §1.7 key includes, e.g. "3 active automations"; null for other keys. */
export function limitText(key: string, limit: number): string | null {
  return LIMIT_COPY[key]?.includes(limit) ?? null;
}

/** "Free includes 3 active automations." (F-15); without the plan, "Your plan includes …" (§4.7). */
export function planIncludes(key: string, limit: number, plan?: PlanName | null): string | null {
  const copy = LIMIT_COPY[key];
  if (!copy) return null;
  return `${plan ? PLAN_NAME[plan] : "Your plan"} includes ${copy.includes(limit)}.`;
}

/** What another plan offers for the same key: "Creator includes 25 active automations." */
export function planOffers(key: string, value: number | null, plan: PlanName): string | null {
  const copy = LIMIT_COPY[key];
  if (!copy) return null;
  return value === null
    ? `${PLAN_NAME[plan]} has no limit on ${copy.unlimited}.`
    : `${PLAN_NAME[plan]} includes ${copy.includes(value)}.`;
}

export type UpgradeCopyInput = {
  code: "entitlement_required" | "quota_exceeded";
  entitlement?: string | null;
  limit?: number | null;
  detail?: string | null;
};

/**
 * The upgrade dialog's title and first sentence for a 402 (§4.7): entitlement_required says
 * "{Feature} is part of Creator and Business."; quota_exceeded names the limit, and for AI credits when they reset.
 */
export function upgradeCopy(
  input: UpgradeCopyInput,
  context: { plan?: PlanName | null; resetsOn?: string | null; now?: Date } = {},
): { title: string; body: string } {
  const key = input.entitlement ?? "";
  if (input.code === "entitlement_required") {
    // A plain Upgrade (the sidebar's, a banner's): no feature was blocked.
    if (key === "pro") {
      return {
        title: "Upgrade to Creator",
        body: "Creator adds Auto replies, WhatsApp, more Instagram accounts, AI replies in automations and higher limits on credits, knowledge, automations and scheduled posts.",
      };
    }
    const feature = FEATURE_COPY[key];
    if (feature) return { title: `${feature.feature} is part of ${feature.plans}`, body: feature.body };
    const named = input.detail?.match(/^(.+?) is part of (Creator and Business|Business|Creator)\.?$/);
    if (named) return { title: `${named[1]} is part of ${named[2]}`, body: `Upgrade to ${named[2] === "Business" ? "Business" : "Creator"} to use it.` };
    return { title: "This is part of a paid plan", body: input.detail || "Upgrade to Creator to use it." };
  }
  const copy = LIMIT_COPY[key];
  if (key === "ai_credits_monthly" && typeof input.limit === "number") {
    return { title: copy.limitTitle, body: aiCreditsExhausted(input.limit, context.resetsOn, context.now) };
  }
  if (copy && typeof input.limit === "number") {
    return { title: copy.limitTitle, body: planIncludes(key, input.limit, context.plan) ?? "" };
  }
  return { title: copy?.limitTitle ?? "Plan limit reached", body: input.detail || "Your plan's limit is reached." };
}

/**
 * Some 402s raised before P8 carry only their detail (T4, T5); the dialog still names what they
 * are about. Every 402 from T8.1 carries its entitlement key (C-049), which wins.
 */
export function inferEntitlement(detail: string | null | undefined): string | null {
  if (!detail) return null;
  if (/^Auto mode is part of/i.test(detail)) return "ai_modes";
  if (/AI replies in automations/i.test(detail)) return "ai_reply_automations";
  if (/AI credits/i.test(detail)) return "ai_credits_monthly";
  if (/active automations/i.test(detail)) return "active_automations";
  if (/scheduled posts/i.test(detail)) return "scheduled_posts_monthly";
  if (/characters of knowledge|knowledge limit/i.test(detail)) return "knowledge_characters";
  return null;
}

const CURRENCY_DIGITS = new Map<string, number>();

function currencyDigits(currency: string): number {
  let digits = CURRENCY_DIGITS.get(currency);
  if (digits === undefined) {
    try {
      digits = new Intl.NumberFormat("en", { style: "currency", currency }).resolvedOptions().maximumFractionDigits ?? 2;
    } catch {
      digits = 2;
    }
    CURRENCY_DIGITS.set(currency, digits);
  }
  return digits;
}

/** A Dodo price in minor units as "₹999" or "$10.50" (§5.1: minor units plus a currency code). */
export function formatPrice(price: { amount_minor: number; currency: string }): string {
  const digits = currencyDigits(price.currency);
  const amount = price.amount_minor / 10 ** digits;
  const whole = Number.isInteger(amount);
  try {
    return new Intl.NumberFormat("en", {
      style: "currency",
      currency: price.currency,
      minimumFractionDigits: whole ? 0 : digits,
      maximumFractionDigits: digits,
    }).format(amount);
  } catch {
    return `${amount} ${price.currency}`;
  }
}

/** "₹999 a month" */
export function pricePerMonth(price: { amount_minor: number; currency: string }): string {
  return `${formatPrice(price)} a month`;
}

/** What was bought: "₹999 a month" or "$81 every 6 months". */
export function pricePerPeriod(price: { amount_minor: number; currency: string; interval: string }): string {
  return price.interval === "six_month" ? `${formatPrice(price)} every 6 months` : pricePerMonth(price);
}

/**
 * P-3: the line under a plan's checkout button, saying what is charged and that it renews. A trial is
 * monthly only (C-174); with `now` the first charge date is shown (Dodo charges when the trial ends).
 * Marketing pages are cached, so they pass no `now` and say "after the trial" instead of a date.
 */
export function renewalLine(price: string, period: BillingPeriod, trialDays: number, now?: Date): string {
  const renews = "Renews until you cancel in Settings → Billing.";
  // No trial: paid at checkout, and the price is already beside the button.
  if (period === "six_month") return "Renews every 6 months until you cancel in Settings → Billing.";
  if (trialDays <= 0) return "Renews monthly until you cancel in Settings → Billing.";
  if (!now) return `Then ${price} a month after the ${trialDays}-day trial. ${renews}`;
  const charge = new Date(now.getTime() + trialDays * 86_400_000);
  const on = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" }).format(charge);
  return `Then ${price} a month from ${on}. ${renews}`;
}

export const billingCopy = {
  upgradeCta: "Upgrade to Creator",
  upgradeToBusiness: "Upgrade to Business",
  /** A paid template on a Free workspace (UI-ISS-072): it can be set up, it runs on Creator. */
  proTemplateNote: "Set it up on Free. It runs on Creator.",
  trialCta: (days: number) => `Start ${days}-day trial`,
  trialOffer: (days: number, price: string | null) =>
    price ? `Try Creator free for ${days} days, then ${price}. Cancel anytime.` : `Try Creator free for ${days} days. Cancel anytime.`,
  proPrice: (price: string) => `Creator is ${price}.`,
  businessPrice: (price: string) => `Business is ${price}.`,
  ownerOnly: "Only the workspace owner can change the plan.",
  askOwner: "Ask an owner of this workspace to upgrade.",
  confirming: "Confirming your payment…",
  confirmingBody: "This takes a few seconds. Your plan changes as soon as the payment is confirmed.",
  confirmed: (plan: string) => `You're on ${plan}`,
  confirmedTrial: "Your Creator trial has started",
  confirmedBody: "Your new limits are ready to use.",
  slow: "Payment received? It can take a minute. We'll email you when your plan is active.",
  checkoutConflict: "This workspace already has a paid plan. Switch plans in Settings › Billing and usage.",
  /** C-212: a checkout that replaces a plan that is ending. */
  replaceWith: (plan: string) => `Choose ${plan}`,
  replaceNote: (current: string) => `Starts when paid for. ${current} ends then, with no refund for the days left.`,
  /** C-209: moving a paid plan to another plan or period. */
  switchTo: (plan: string, sixMonths: boolean) => (sixMonths ? `Switch to ${plan}, 6 months` : `Switch to ${plan}`),
  switchTitle: (plan: string, sixMonths: boolean) => (sixMonths ? `Switch to ${plan}, billed every 6 months?` : `Switch to ${plan}?`),
  switchDueNow: (amount: string) => `You pay ${amount} now for the rest of this billing period, charged to your saved card.`,
  switchNothingDue: "Nothing to pay now.",
  switchCredit: (amount: string) => `${amount} goes to your credit and pays your next bills.`,
  switchRenews: (price: string, date: string) => `Then ${price}, renewing on ${date}.`,
  switchDowngrade: (plan: string) =>
    `Anything above ${plan}'s limits pauses, such as extra automations or connected accounts. Nothing is deleted.`,
  switchPay: (amount: string) => `Pay ${amount} and switch`,
  switchConfirm: (plan: string) => `Switch to ${plan}`,
  switchKeep: (plan: string) => `Keep ${plan}`,
  switchStarted: (plan: string) => `Switching to ${plan}. Your plan updates in a few seconds.`,
  switchPreviewFailed: "We couldn't get the price of this change. Try again in a moment.",
  planUnavailable: "That plan isn't available yet.",
  paymentsUnavailable: "Payments aren't available right now. Try again in a few minutes.",
  /** C-149: billing isn't set up on this server, so only Free exists for now. */
  paidPlansSoon: "Paid plans aren't available yet. Everything on Free keeps working.",
  billingUnavailable: "Paid plans aren't available yet.",
  noBillingAccount: "There's no billing account for this workspace yet. It's created when you upgrade.",
  cancelled: (plan: string, date: string) => `${plan} until ${date}`,
  resumed: (plan: string) => `${plan} will renew as usual`,
} as const;

/** FR-BIL-06, F-15: the owner's banner while the subscription is on hold. */
export function paymentFailedBanner(graceUntil: string | null): string {
  return graceUntil
    ? `Payment failed. Update your payment method by ${graceUntil} to keep your plan`
    : "Payment failed. Update your payment method to keep your plan";
}

/** The owner's reminder in the last days of a trial (Dodo charges the card when it ends). */
export function trialEndingBanner(daysLeft: number, endsOn: string, renews: boolean, price: string | null): string {
  const when = daysLeft <= 1 ? "tomorrow" : `in ${daysLeft} days`;
  if (!renews) return `Your Creator trial ends ${when}, on ${endsOn}. The workspace moves to Free then`;
  return price
    ? `Your Creator trial ends ${when}, on ${endsOn}. Creator then continues at ${price}`
    : `Your Creator trial ends ${when}, on ${endsOn}. Creator then continues on your card`;
}

// ---- notifications and push (P8: FR-NOT-03, FR-NOT-04, F-19, UX-SCR-07)

export const PUSH_EVENT_COPY = {
  needs_you: { label: "Needs you", hint: "A conversation the AI handed to you." },
  new_lead: { label: "New lead", hint: "Someone looks ready to buy." },
  window_closing: { label: "Reply window closing", hint: "A lead's 24-hour reply window is about to close." },
  account: { label: "Account problems", hint: "An account needs reconnecting or was disconnected." },
} as const;

export const unsubscribeCopy = {
  working: "Unsubscribing…",
  doneTitle: "You're unsubscribed",
  done: (workspace: string) =>
    `You won't get the weekly digest for ${workspace} any more. Turn it back on anytime in Settings → Notifications.`,
  invalidTitle: "This link doesn't work",
  invalid:
    "It may be incomplete, or from a workspace you've left. You can change your emails in Settings → Notifications.",
  missingTitle: "This link is incomplete",
  missing: "Open the unsubscribe link from the email again, or change your emails in Settings → Notifications.",
  failedTitle: "That didn't work",
} as const;
