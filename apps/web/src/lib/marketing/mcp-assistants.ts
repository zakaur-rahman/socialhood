/**
 * GR-50: /mcp/claude and /mcp/chatgpt, one landing page per AI app. Setup steps mirror
 * connect-ai.ts `clientGuides` (never a second copy of the address or the plan numbers); the asks
 * use tools in mcp-tools.json. Not to claim: file uploads from claude.ai or ChatGPT chats (those
 * sandboxes can't reach the media library; importing from a public link works), a listing in
 * ChatGPT's apps, sending DMs from the AI, "official" or "verified" partner wording.
 */

import { MCP_PAGE_PATH } from "./mcp-page";

export type AssistantAsk = { prompt: string; result: string };

export type AssistantPage = {
  slug: "claude" | "chatgpt";
  path: string;
  /** The id of the matching guide in connect-ai.ts clientGuides. */
  guideId: "claude" | "chatgpt";
  name: string;
  h1: string;
  lede: string;
  meta: { title: string; description: string };
  asks: readonly AssistantAsk[];
  /** Steps in Amplychat or the app that clientGuides doesn't cover. */
  extraSteps: readonly string[];
  limits: readonly string[];
  faq: readonly { question: string; answer: string }[];
};

export const MCP_CLAUDE_PATH = `${MCP_PAGE_PATH}/claude`;
export const MCP_CHATGPT_PATH = `${MCP_PAGE_PATH}/chatgpt`;
export const MCP_ASSISTANTS_UPDATED = "2026-12-18";

const COMMON_LIMITS = [
  "It can't send a message or a comment reply. It can write a draft reply that you send from Amplychat.",
  "A scheduled or published post, a change or cancel of a scheduled post, and any automation change need a preview and your yes first.",
  "New knowledge is not used until you approve it in Amplychat.",
  "It can do only what your role in the workspace allows, within your plan's limits and daily tool-call limit.",
];

const MEDIA_LIMIT =
  "It can't upload a file from the chat into your media library. It can import a photo or video from a public link, after a preview, or you can add the file in Amplychat.";

export const CLAUDE_PAGE: AssistantPage = {
  slug: "claude",
  path: MCP_CLAUDE_PATH,
  guideId: "claude",
  name: "Claude",
  h1: "Use Amplychat in Claude",
  lede: "Add Amplychat to Claude as a custom connector, or to Claude Code with one command. Then ask Claude to schedule Instagram posts, read your DMs and comments, and pull your analytics.",
  meta: {
    title: "Use Amplychat in Claude: schedule posts, read DMs",
    description:
      "Connect Amplychat to Claude as a custom connector or in Claude Code. Schedule Instagram posts, sum up DMs and comments and read analytics, with a preview first.",
  },
  asks: [
    { prompt: "What did people ask in my DMs this week?", result: "Claude lists your recent conversations and reads them, then gives you the questions in one short list (list_conversations, get_conversation)." },
    { prompt: "Schedule this photo for Friday at 6 pm with this caption.", result: "Claude saves the post and shows a preview with the time, the account and the checklist. It is scheduled only after your yes (create_post)." },
    { prompt: "What are people saying under my last post?", result: "Claude reads the comments and gives you the topics and the mood (get_post_comments_summary)." },
    { prompt: "Which posts did best this month?", result: "Claude reads your post analytics and ranks the posts (get_analytics_summary)." },
    { prompt: "Draft a reply to the latest pricing question.", result: "Claude saves a draft reply in the conversation. You read it and send it from Amplychat (draft_reply)." },
    { prompt: "When is the best time to post this week?", result: "Claude reads your best posting times and suggests slots (get_best_times)." },
  ],
  extraSteps: [
    "On Team and Enterprise plans, an Owner adds the connector for everyone.",
    "In Claude Code, run the add command from the setup guide, then run /mcp and sign in. An API key works too.",
  ],
  limits: [...COMMON_LIMITS, MEDIA_LIMIT, "Claude Code can upload an edited video straight to your media library. The Claude app can't."],
  faq: [
    { question: "Which Claude plans can add Amplychat?", answer: "Any Claude plan can add a custom connector, and the Free plan can add one. On Team and Enterprise an Owner adds it." },
    { question: "Does Claude work in the Claude app and Claude Code?", answer: "Yes. The connector works in claude.ai, the desktop app and mobile once added. Claude Code uses one command and either a sign-in or an API key." },
    { question: "Will Claude post without asking me?", answer: "No. Amplychat refuses to schedule or publish until Claude has shown you a preview. If you set Claude to always allow Amplychat's tools, it can give that yes itself, so keep approvals on for changes." },
    { question: "Can Claude upload a video from my computer?", answer: "Not in the Claude app. In Claude Code it can upload a video you edited. In the app it can import a file from a public link." },
    { question: "Does it cost extra?", answer: "No. It is part of your Amplychat plan and its limits. Claude is billed by Anthropic under your Claude plan." },
  ],
};

export const CHATGPT_PAGE: AssistantPage = {
  slug: "chatgpt",
  path: MCP_CHATGPT_PATH,
  guideId: "chatgpt",
  name: "ChatGPT",
  h1: "Use Amplychat in ChatGPT",
  lede: "Connect Amplychat to ChatGPT through developer mode. Then ask ChatGPT to schedule Instagram posts, read your DMs and comments, and pull your analytics.",
  meta: {
    title: "Use Amplychat in ChatGPT: schedule posts, read DMs",
    description:
      "Connect Amplychat to ChatGPT with developer mode. Schedule Instagram posts, sum up DMs and comments and read analytics, with a preview and your yes first.",
  },
  asks: [
    { prompt: "Sum up this week's DMs.", result: "ChatGPT reads your recent conversations and tells you what people asked (list_conversations, get_conversation)." },
    { prompt: "Schedule a post for tomorrow at 9 am with this caption.", result: "ChatGPT shows a preview of the post and waits. It is scheduled after your yes (create_post)." },
    { prompt: "Summarise the comments on my latest post.", result: "ChatGPT reads the comments and gives you the topics and the mood (get_post_comments_summary)." },
    { prompt: "How did my posts do last week?", result: "ChatGPT reads your analytics and lists the best ones (get_analytics_summary)." },
    { prompt: "What's scheduled for next week?", result: "ChatGPT lists your scheduled posts (list_scheduled_posts)." },
    { prompt: "Import this photo from a link and use it in a post.", result: "ChatGPT shows a preview, imports the file from the public link into your media library and can use it in a post (import_media_from_url)." },
  ],
  extraSteps: [
    "Developer mode is in beta for ChatGPT Business, Enterprise and Edu, and an admin turns it on. Amplychat is not yet listed in ChatGPT's apps.",
  ],
  limits: [...COMMON_LIMITS, MEDIA_LIMIT, "ChatGPT also asks you to confirm every action that changes something before it runs."],
  faq: [
    { question: "Is Amplychat in the ChatGPT app store?", answer: "Not yet. For now you add it through developer mode, which an admin turns on." },
    { question: "Which ChatGPT plans can connect it?", answer: "Developer mode is in beta for ChatGPT Business, Enterprise and Edu. Ask your workspace admin to turn it on." },
    { question: "Will ChatGPT post without asking me?", answer: "No. Amplychat requires a preview before a post is scheduled or published, and ChatGPT asks you to confirm actions that change something." },
    { question: "Can ChatGPT upload files to my media library?", answer: "No. It can import a photo or video from a public link, after a preview. You can also add files in Amplychat." },
    { question: "Does it cost extra?", answer: "No. It is part of your Amplychat plan and its limits. ChatGPT is billed by OpenAI under your ChatGPT plan." },
  ],
};

export const ASSISTANT_PAGES = [CLAUDE_PAGE, CHATGPT_PAGE] as const;
