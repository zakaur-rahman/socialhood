import { McpAssistantView } from "@/components/marketing/developers/McpAssistantView";
import { CHATGPT_PAGE } from "@/lib/marketing/mcp-assistants";
import { pageMetadata } from "@/lib/marketing/seo";

export const metadata = pageMetadata({ ...CHATGPT_PAGE.meta, path: CHATGPT_PAGE.path });

/** GR-50: Amplychat in chatgpt. Static. */
export default function McpCHATGPTPage() {
  return <McpAssistantView page={CHATGPT_PAGE} />;
}
