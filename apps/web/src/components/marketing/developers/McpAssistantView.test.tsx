import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ASSISTANT_PAGES } from "@/lib/marketing/mcp-assistants";
import tools from "@/lib/marketing/mcp-tools.json";
import { DESCRIPTION_MAX, TITLE_MAX, pageMetadata } from "@/lib/marketing/seo";
import { PAGE_UPDATED, PUBLIC_PATHS } from "@/lib/marketing/site";
import { llmsText } from "@/lib/marketing/llms";

import { McpAssistantView } from "./McpAssistantView";
import { McpProductView } from "./McpProductView";

const CLAIMS = /\b(the best (app|tool|inbox|platform)|#1|number one|leading|official partner|verified partner|tiktok)\b/i;
const toolNames = new Set(tools.tools.map((t) => t.name));

describe.each(ASSISTANT_PAGES)("/mcp/$slug (GR-50)", (page) => {
  it("has one h1, the sections and links back to /mcp and the setup guide", () => {
    const { container } = render(<McpAssistantView page={page} apiBase="https://api.amplychat.com" />);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(page.h1);
    for (const name of [`What you can ask ${page.name}`, `Connect ${page.name}`]) {
      expect(screen.getByRole("heading", { level: 2, name })).toBeInTheDocument();
    }
    expect(screen.getAllByText(/https:\/\/api\.amplychat\.com\/mcp/).length).toBeGreaterThan(0);
    const hrefs = [...container.querySelectorAll("main a")].map((a) => a.getAttribute("href"));
    expect(hrefs).toContain("/mcp");
    expect(hrefs).toContain("/developers/mcp");
  });

  it("keeps metadata within limits and uses only real tools and routes", () => {
    const meta = pageMetadata({ ...page.meta, path: page.path });
    expect(meta.alternates?.canonical).toBe(page.path);
    expect(page.meta.title.length).toBeLessThanOrEqual(TITLE_MAX);
    expect(page.meta.description.length).toBeLessThanOrEqual(DESCRIPTION_MAX);
    expect(page.asks.length).toBeGreaterThanOrEqual(5);
    expect(page.faq.length).toBeGreaterThanOrEqual(4);
    for (const ask of page.asks) {
      const names = /\(([a-z_, ]+)\)\.?$/.exec(ask.result)?.[1].split(", ") ?? [""];
      for (const name of names) expect(toolNames.has(name), `${ask.prompt}: ${name}`).toBe(true);
    }
    expect(JSON.stringify([page.asks, page.limits, page.faq])).not.toMatch(CLAIMS);
  });

  it("is registered in the sitemap lists and llms.txt", () => {
    expect(PUBLIC_PATHS).toContain(page.path);
    expect((PAGE_UPDATED as Record<string, string>)[page.path]).toBeTruthy();
    expect(llmsText()).toContain(page.path);
  });
});

it("/mcp links to both assistant pages", () => {
  const { container } = render(<McpProductView />);
  const hrefs = [...container.querySelectorAll("main a")].map((a) => a.getAttribute("href"));
  expect(hrefs).toContain("/mcp/claude");
  expect(hrefs).toContain("/mcp/chatgpt");
});
