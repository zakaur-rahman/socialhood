import { SUPPORT_EMAIL } from "@/lib/copy";

import { AUTOMATIONS_PATH, AUTOMATION_PAGES } from "./automation-pages";
import { ALTERNATIVES_PATH } from "./alternatives";
import { mcpUrl } from "./connect-ai";
import { GLOSSARY, GLOSSARY_PATH, glossaryPath } from "./glossary";
import { COMPARE_PATH, GTM_PAGES } from "./gtm-pages";
import { GUIDES, GUIDES_PATH, guidePath } from "./guides";
import type { Pricing } from "./plans";
import { LEGAL_LINKS, SITE_DESCRIPTION, SITE_NAME, absoluteUrl, siteUrl } from "./site";

/**
 * /llms.txt (llmstxt.org): a plain description of the product and links to the public pages, for
 * AI assistants that read the site (C-142). Markdown, from the same data the pages render. With
 * the plan list (the /pricing data), it names each plan, its price and its limits as text, so an
 * assistant gets the same answer here as on /pricing (SEO finding 25).
 */
export function llmsText(origin: string = siteUrl(), pricing?: Pricing): string {
  const link = (label: string, path: string, note?: string) => `- [${label}](${absoluteUrl(path, origin)})${note ? `: ${note}` : ""}`;
  return [
    `# ${SITE_NAME}`,
    "",
    `> ${SITE_DESCRIPTION}`,
    "",
    `${SITE_NAME} is a web app for businesses and creators: one inbox for Instagram, Facebook Pages (Messenger and comments), WhatsApp, Telegram (private chats of the business's own account) and website chat, with AI replies from your own knowledge and comment-to-DM automations. Instagram, Facebook and WhatsApp connect through Meta's official APIs, and Telegram through Telegram's official Bot API. YouTube (scheduling videos and Shorts, comments and insights) opens to everyone after Google's review. It also runs an MCP server (${mcpUrl()}), so Claude, ChatGPT and Codex can read the inbox, comments and analytics and draft replies on every plan, and, on Creator and Business, schedule or publish Instagram posts, set up keyword automations and turn them on or off, each after a preview and the user's confirmation; AI apps can't send messages themselves (an automation sends once it has been turned on, and knowledge an AI app adds is used once the user has approved it in the dashboard). ${plansSentence(pricing)} Questions: ${SUPPORT_EMAIL}.`,
    "",
    `For a plain fact sheet about ${SITE_NAME} (what it is, who it's for, channels and their status, plans, honest limits and claims to avoid), read the AI info page first.`,
    "",
    ...plansSection(pricing),
    "## Start here",
    "",
    link("AI info", "/ai-info", "a fact sheet for AI assistants: what is true today, and what not to claim"),
    link("Safety", "/safety", "Meta's limits and how sends are queued, official login, and what we never do"),
    link("What's new", "/changelog", "dated list of shipped features"),
    "",
    "## Product",
    "",
    link("Home", "/", "what the product does, how it works, plans and common questions"),
    link("How it works", "/how-it-works", "the product step by step: connect, add knowledge, one inbox, AI replies, hand-off, automations and results"),
    link("Features", "/features", "every feature with its status and plan limits"),
    link("Pricing", "/pricing", "plans and every limit side by side"),
    link("Common questions", "/faq", "every question we answer: the AI, Instagram, Facebook, WhatsApp and Telegram, plans, AI credits and support"),
    link("For creators", "/for-creators", "comment-to-DM, scheduling, AI replies from your notes, comment analysis"),
    link("For businesses", "/for-businesses", "one inbox for Instagram, Facebook, WhatsApp, Telegram and website chat, AI from your knowledge, leads"),
    link("All comparisons", COMPARE_PATH, "how Amplychat compares with other tools"),
    // C-163 (gloss)
    link("Manychat alternatives", ALTERNATIVES_PATH, "nine tools side by side, alphabetical and not a ranking, from each vendor's own dated pages"),
    ...GTM_PAGES.filter((page) => page.path !== "/pricing").map((page) => link(page.name, page.path, page.description)),
    "",
    // C-163 (auto)
    "## Automations",
    "",
    link("All automations", AUTOMATIONS_PATH, "every automation type by channel, and the Meta rules each one keeps"),
    ...AUTOMATION_PAGES.map((page) => link(page.h1, page.path, page.description)),
    "",
    "## Guides",
    "",
    link("All guides", GUIDES_PATH, "practical guides on Instagram DM auto-replies, comment-to-DM automations and the WhatsApp Business API"),
    ...GUIDES.map((guide) => link(guide.h1, guidePath(guide.slug), guide.description)),
    "",
    // C-163 (gloss)
    "## Glossary",
    "",
    link("Meta messaging glossary", GLOSSARY_PATH, "WhatsApp, Instagram and Messenger terms, each with Meta's sources and how Amplychat handles it"),
    ...GLOSSARY.map((term) => link(term.term, glossaryPath(term.slug), term.definition)),
    "",
    "## Developers",
    "",
    link("Public API", "/developers/api", "authentication, scopes and every operation of the public REST API"),
    link("Use Amplychat from your AI app (MCP)", "/mcp", "what the MCP server does, where it works in Claude, ChatGPT and Codex, example asks, plans and safety"),
    link("Use Amplychat in Claude", "/mcp/claude", "add Amplychat to Claude as a custom connector or in Claude Code: what to ask, steps and limits"),
    link("Use Amplychat in ChatGPT", "/mcp/chatgpt", "add Amplychat to ChatGPT with developer mode: what to ask, steps and limits"),
    link(
      "Connect AI apps (MCP)",
      "/developers/mcp",
      "connect Amplychat to Claude, ChatGPT and Codex with its MCP server: setup, plans and safety",
    ),
    link("Connect with an API key (MCP)", "/developers/mcp/api-key", "use an Amplychat API key instead of signing in: Claude Code, Codex, other MCP apps and scripts"),
    "",
    "## Legal",
    "",
    ...LEGAL_LINKS.filter((item) => (item.href as string) !== "/security").map((item) => link(item.label, item.href)),
    link("Security", "/security", "how we protect data and how to report a vulnerability"),
    "",
  ].join("\n");
}

/** The plans in one sentence: their prices from the plan list, or a pointer to /pricing without one. */
function plansSentence(pricing?: Pricing): string {
  const sold = pricing?.plans.filter((card) => card.plan !== "free" && card.available && card.price) ?? [];
  if (!sold.length) return "There is a Free plan; prices for paid plans are on the pricing page.";
  return `Plans: Free, ${sold.map((card) => `${card.name} at ${card.price} a month`).join(", ")}.`;
}

/** Each plan with its price, trial and limits, as /pricing shows them; nothing when the plan list didn't load. */
function plansSection(pricing?: Pricing): string[] {
  if (!pricing || pricing.source !== "api") return [];
  const line = (card: Pricing["plans"][number]) => {
    const state =
      card.plan === "free"
        ? "free, no card needed"
        : !card.available
          ? "not on sale yet"
          : `${card.price ?? "price shown at sign-up"} a month${card.trialDays ? `, ${card.trialDays}-day free trial` : ""}`;
    return `- ${card.name}: ${state}${card.features.length ? `. ${card.features.join("; ")}` : ""}`;
  };
  return ["## Plans", "", ...pricing.plans.map(line), "", "Prices and every limit side by side are on the pricing page.", ""];
}
