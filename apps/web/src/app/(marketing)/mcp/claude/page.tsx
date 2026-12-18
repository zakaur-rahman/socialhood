import { McpAssistantView } from "@/components/marketing/developers/McpAssistantView";
import { CLAUDE_PAGE } from "@/lib/marketing/mcp-assistants";
import { pageMetadata } from "@/lib/marketing/seo";

export const metadata = pageMetadata({ ...CLAUDE_PAGE.meta, path: CLAUDE_PAGE.path });

/** GR-50: Amplychat in claude. Static. */
export default function McpCLAUDEPage() {
  return <McpAssistantView page={CLAUDE_PAGE} />;
}
