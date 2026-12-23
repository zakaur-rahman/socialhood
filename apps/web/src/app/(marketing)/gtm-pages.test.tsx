import { render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Metadata } from "next";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SUPPORT_EMAIL } from "@/lib/copy";
import { latestChecked } from "@/lib/marketing/competitor-note";
import {
  COMPARE_AISENSY,
  COMPARE_CREATORFLOW,
  COMPARE_GROUPS,
  COMPARE_INRO,
  COMPARE_INSTANTDM,
  COMPARE_INTERAKT,
  COMPARE_LINKDM,
  COMPARE_MANYCHAT,
  COMPARE_PATH,
  COMPARE_RESPOND_IO,
  COMPARE_SPUR,
  COMPARE_WATI,
  FEATURE_AI_INBOX,
  FEATURE_COMMENT_INTELLIGENCE,
  FEATURE_PUBLISHING,
  GTM_PAGES,
  PRICING_PATH,
  SWITCH_PAGE,
  type GtmPage,
} from "@/lib/marketing/gtm-pages";
import { GUIDES, guidePath } from "@/lib/marketing/guides";
import { PUBLIC_PATHS } from "@/lib/marketing/site";
import { plansFetch, plansFixture } from "@/test/plans";

import ComparisonAisensy, { metadata as aisensyMetadata } from "./compare/aisensy/page";
import ComparisonCreatorflow, { metadata as creatorflowMetadata } from "./compare/creatorflow/page";
import ComparisonInro, { metadata as inroMetadata } from "./compare/inro/page";
import ComparisonInstantdm, { metadata as instantdmMetadata } from "./compare/instantdm/page";
import ComparisonInterakt, { metadata as interaktMetadata } from "./compare/interakt/page";
import ComparisonLinkdm, { metadata as linkdmMetadata } from "./compare/linkdm/page";
import ComparisonManychat, { metadata as manychatMetadata } from "./compare/manychat/page";
import CompareHub, { metadata as compareHubMetadata } from "./compare/page";
import ComparisonRespondIo, { metadata as respondIoMetadata } from "./compare/respond-io/page";
import ComparisonSpur, { metadata as spurMetadata } from "./compare/spur/page";
import ComparisonWati, { metadata as watiMetadata } from "./compare/wati/page";
import FeatureAiInbox, { metadata as aiInboxMetadata } from "./features/ai-inbox/page";
import FeatureComments, { metadata as commentsMetadata } from "./features/comment-intelligence/page";
import FeaturePublishing, { metadata as publishingMetadata } from "./features/publishing/page";
import PricingPage, { generateMetadata as pricingMetadata, revalidate } from "./pricing/page";
import SwitchPage, { metadata as switchMetadata } from "./switch-from-manychat/page";

class IdleObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return [];
  }
}

const PAGES: { page: GtmPage; Component: () => ReactElement; metadata: Metadata }[] = [
  { page: SWITCH_PAGE, Component: SwitchPage, metadata: switchMetadata },
  { page: COMPARE_MANYCHAT, Component: ComparisonManychat, metadata: manychatMetadata },
  { page: COMPARE_INTERAKT, Component: ComparisonInterakt, metadata: interaktMetadata },
  { page: COMPARE_LINKDM, Component: ComparisonLinkdm, metadata: linkdmMetadata },
  { page: COMPARE_INSTANTDM, Component: ComparisonInstantdm, metadata: instantdmMetadata },
  { page: COMPARE_INRO, Component: ComparisonInro, metadata: inroMetadata },
  { page: COMPARE_CREATORFLOW, Component: ComparisonCreatorflow, metadata: creatorflowMetadata },
  { page: COMPARE_WATI, Component: ComparisonWati, metadata: watiMetadata },
  { page: COMPARE_AISENSY, Component: ComparisonAisensy, metadata: aisensyMetadata },
  { page: COMPARE_SPUR, Component: ComparisonSpur, metadata: spurMetadata },
  { page: COMPARE_RESPOND_IO, Component: ComparisonRespondIo, metadata: respondIoMetadata },
  { page: FEATURE_COMMENT_INTELLIGENCE, Component: FeatureComments, metadata: commentsMetadata },
  { page: FEATURE_AI_INBOX, Component: FeatureAiInbox, metadata: aiInboxMetadata },
  { page: FEATURE_PUBLISHING, Component: FeaturePublishing, metadata: publishingMetadata },
];

it("every go-to-market page is rendered by a test here", () => {
  expect(PAGES.map((entry) => entry.page)).toEqual(expect.arrayContaining(GTM_PAGES));
  expect(PAGES).toHaveLength(GTM_PAGES.length);
});

describe.each(PAGES)("$page.path", ({ page, Component, metadata }) => {
  it("has its metadata, Open Graph and a sitemap entry", () => {
    // C-162: a title that already names Amplychat isn't suffixed with it again.
    const named = page.title.includes("Amplychat");
    expect(metadata.title).toEqual(named ? { absolute: page.title } : page.title);
    expect(metadata.description).toBe(page.description);
    expect(metadata.alternates?.canonical).toBe(page.path);
    expect(metadata).toMatchObject({
      openGraph: { url: page.path, title: named ? page.title : `${page.title} · Amplychat`, images: [expect.objectContaining({ url: "/og.png" })] },
      twitter: { card: "summary_large_image" },
    });
    expect(PUBLIC_PATHS).toContain(page.path);
    expect(page.description.length).toBeLessThanOrEqual(300);
  });

  it("has one h1, h2 sections, a sign-up and internal links", () => {
    render(<Component />);
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(page.h1);
    expect(screen.getAllByRole("heading", { level: 2 }).length).toBeGreaterThanOrEqual(3);
    expect(screen.getAllByRole("link", { name: /Start free/ })[0]).toHaveAttribute("href", "/sign-up");
    expect(screen.getByRole("link", { name: "See plans and limits" })).toHaveAttribute("href", PRICING_PATH);
    const keepReading = within(screen.getByRole("region", { name: "Keep reading" }));
    for (const link of page.related) expect(keepReading.getByRole("link", { name: link.label })).toHaveAttribute("href", link.href);
    // A related link is a public page or a guide (C-163: the feature pages link their guides).
    const routes = [...PUBLIC_PATHS, ...GUIDES.map((guide) => guidePath(guide.slug))] as readonly string[];
    expect(page.related.every((link) => routes.includes(link.href))).toBe(true);
  });
});

describe("the content rules (GR-37)", () => {
  it("never claims a ranking, and puts no price of ours in a comparison (the pricing page owns them)", () => {
    for (const page of GTM_PAGES) {
      expect(JSON.stringify(page)).not.toMatch(/\bthe best\b|\bcheapest\b|#1|number one|market leader|\bleading\b|best[- ]in[- ]class/i);
      for (const row of page.compare?.rows ?? []) {
        const text = row.ours.text ?? "";
        // SEO finding 25: a typed-in price could drift from /pricing, so a row links there instead.
        expect(text, row.feature).not.toMatch(/[$₹€£]\s?\d/);
      }
    }
  });

  it("every competitor cell has a source comment right above it, naming a date", () => {
    const lines = readFileSync(join(process.cwd(), "src/lib/marketing/gtm-pages.ts"), "utf8").split("\n");
    const theirs = lines.flatMap((line, index) => (/^\s+theirs: \{/.test(line) ? [index] : []));
    expect(theirs.length).toBe(GTM_PAGES.flatMap((page) => page.compare?.rows ?? []).length);
    for (const index of theirs) {
      expect(lines[index - 1]).toMatch(/\/\/ source: .*\b2026-1[0-2]-\d\d\b/);
    }
  });

  it("never says a competitor lacks something: only 'not found'", () => {
    for (const page of GTM_PAGES) {
      for (const row of page.compare?.rows ?? []) expect(row.theirs.status).not.toBe("no");
    }
  });

  it("C-168: every comparison has the MCP row, ours from connect-ai's facts, theirs sourced", () => {
    for (const page of GTM_PAGES.filter((item) => item.compare)) {
      const row = page.compare!.rows.find((item) => item.feature === "Use from Claude or ChatGPT (MCP)");
      expect(row, page.path).toBeDefined();
      expect(row!.ours.text).toMatch(/Claude, ChatGPT and Codex/);
      expect(row!.ours.text).toMatch(/can't send messages/);
      expect(page.honesty.some((line) => /MCP row was checked on (1 November|24 December) 2026/.test(line)), page.path).toBe(true);
    }
    const theirs = (page: GtmPage) => page.compare!.rows.find((item) => item.feature === "Use from Claude or ChatGPT (MCP)")!.theirs.status;
    expect([COMPARE_INSTANTDM, COMPARE_INRO, COMPARE_WATI, COMPARE_SPUR, COMPARE_RESPOND_IO].map(theirs)).toEqual(Array(5).fill("yes"));
    expect([COMPARE_MANYCHAT, COMPARE_INTERAKT, COMPARE_LINKDM, COMPARE_CREATORFLOW, COMPARE_AISENSY].map(theirs)).toEqual(
      Array(5).fill("not-found"),
    );
  });

  it("describes what waits on the owner honestly", () => {
    const status = (page: GtmPage, feature: string) => page.compare?.rows.find((row) => row.feature === feature)?.ours;
    expect(status(COMPARE_MANYCHAT, "Broadcasts")?.status).toBe("soon");
    expect(status(COMPARE_MANYCHAT, "Live comments, ads, entry links and QR codes")?.status).toBe("yes");
    expect(status(COMPARE_INTERAKT, "Bulk WhatsApp campaigns")?.status).toBe("soon");
    expect(status(COMPARE_INTERAKT, "Product catalogue")?.text).toMatch(/Shopify sync is coming soon/);
    for (const page of [COMPARE_LINKDM, COMPARE_WATI, COMPARE_AISENSY, COMPARE_SPUR, COMPARE_RESPOND_IO]) expect(status(page, "Broadcasts")?.status).toBe("soon");
    expect(status(COMPARE_WATI, "Catalogue and commerce")?.status).toBe("approval");
    expect(status(COMPARE_SPUR, "Shopify and catalogue")?.text).toMatch(/Shopify sync is coming soon/);
    for (const page of [COMPARE_WATI, COMPARE_AISENSY, COMPARE_SPUR, COMPARE_RESPOND_IO]) {
      expect(status(page, "Meta's WhatsApp fees")?.text).toBe("You pay Meta directly through your own WhatsApp Business account. Amplychat adds no markup.");
    }
    for (const page of [COMPARE_LINKDM, COMPARE_INSTANTDM, COMPARE_INRO, COMPARE_CREATORFLOW, COMPARE_WATI, COMPARE_AISENSY, COMPARE_SPUR, COMPARE_RESPOND_IO]) {
      expect(status(page, "Channels")?.text).toMatch(/Facebook Pages with Messenger/);
    }
  });
});

describe("Switch from Manychat", () => {
  it("lists what can be rebuilt, what is added and what differs, and cites its sources", () => {
    render(<SwitchPage />);
    expect(screen.getByRole("heading", { level: 2, name: "What you can rebuild here" })).toBeInTheDocument();
    expect(screen.getByText(/no one-click import from Manychat/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Flat plans" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "What is different, so you can decide" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Amplychat vs Manychat" })).toHaveAttribute("href", "/compare/manychat");
    expect(screen.getByRole("link", { name: /Kanal/ })).toHaveAttribute("href", "https://getkanal.com/blog/manychat-instagram");
    expect(screen.getByRole("img", { name: /automation editor's preview/ })).toBeInTheDocument();
  });
});

describe("Amplychat vs Manychat", () => {
  it("is a table with row headers, a status for each side and the sources with dates", () => {
    render(<ComparisonManychat />);
    const table = screen.getByRole("table", { name: "Amplychat and Manychat feature by feature" });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Feature", "Amplychat", "Manychat"]);
    const row = within(table).getByRole("row", { name: /^Broadcasts/ });
    expect(within(row).getAllByText("Coming soon")).toHaveLength(1);
    expect(within(table).getByRole("row", { name: /^Publishing posts/ })).toHaveTextContent("Not found");
    expect(screen.getByText(/Manychat's own help centre and product updates, checked on 29 October 2026/)).toBeInTheDocument();
    expect(screen.getAllByText(/read 29 October 2026/).length).toBeGreaterThan(3);
    expect(screen.getByRole("link", { name: "Manychat help: Pro plan" })).toHaveAttribute("href", expect.stringMatching(/^https:\/\/help\.manychat\.com\//));
  });
});

describe("Amplychat vs Interakt", () => {
  it("cites Interakt's pricing page with the date read and says its prices change", () => {
    render(<ComparisonInterakt />);
    expect(screen.getByRole("link", { name: "Interakt pricing" })).toHaveAttribute("href", "https://www.interakt.shop/pricing/");
    expect(screen.getByText(/read 29 October 2026/)).toBeInTheDocument();
    expect(screen.getByText(/check interakt.shop before you decide/)).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /^Payments and checkout in chat/ })).toHaveTextContent(/Yes.*Razorpay/);
  });
});

describe("the trademark and no-affiliation note", () => {
  const COMPETITOR_PAGES = [
    { name: "Manychat", Component: SwitchPage, page: SWITCH_PAGE },
    { name: "Manychat", Component: ComparisonManychat, page: COMPARE_MANYCHAT },
    { name: "Interakt", Component: ComparisonInterakt, page: COMPARE_INTERAKT },
    { name: "LinkDM", Component: ComparisonLinkdm, page: COMPARE_LINKDM },
    { name: "InstantDM", Component: ComparisonInstantdm, page: COMPARE_INSTANTDM },
    { name: "Inrō", Component: ComparisonInro, page: COMPARE_INRO },
    { name: "CreatorFlow", Component: ComparisonCreatorflow, page: COMPARE_CREATORFLOW },
    { name: "Wati", Component: ComparisonWati, page: COMPARE_WATI },
    { name: "AiSensy", Component: ComparisonAisensy, page: COMPARE_AISENSY },
    { name: "Spur", Component: ComparisonSpur, page: COMPARE_SPUR },
    { name: "respond.io", Component: ComparisonRespondIo, page: COMPARE_RESPOND_IO },
  ];

  it.each(COMPETITOR_PAGES)("names $name, says we aren't affiliated and dates the check", ({ name, Component, page }) => {
    expect(page.competitor).toBe(name);
    // C-168: the MCP row's sources were read on 1 November 2026 where a vendor has its own MCP page.
    const mcpSourced = [COMPARE_MANYCHAT, COMPARE_INRO, COMPARE_WATI, COMPARE_SPUR].includes(page);
    const [checked, day] =
      page === COMPARE_RESPOND_IO ? ["2026-12-24", "24 December 2026"] : mcpSourced ? ["2026-11-01", "1 November 2026"] : ["2026-10-29", "29 October 2026"];
    expect(latestChecked(page)).toBe(checked);
    render(<Component />);
    const note = screen.getByText(new RegExp(`^${name} is a trademark of its owner`));
    expect(note).toHaveTextContent(
      `${name} is a trademark of its owner. Amplychat isn't affiliated with or endorsed by ${name}. Details checked on ${day}. If something has changed, tell us at ${SUPPORT_EMAIL}.`,
    );
    expect(within(note).getByRole("link", { name: SUPPORT_EMAIL })).toHaveAttribute("href", `mailto:${SUPPORT_EMAIL}`);
  });

  it("is not on the feature pages", () => {
    for (const page of [FEATURE_COMMENT_INTELLIGENCE, FEATURE_AI_INBOX, FEATURE_PUBLISHING]) expect(page.competitor).toBeUndefined();
    render(<FeatureAiInbox />);
    expect(screen.queryByText(/is a trademark of its owner/)).not.toBeInTheDocument();
  });
});

describe("the new comparisons (C-156)", () => {
  it.each([
    { Component: ComparisonLinkdm, page: COMPARE_LINKDM, source: "LinkDM pricing", url: "https://linkdm.com/pricing" },
    { Component: ComparisonInstantdm, page: COMPARE_INSTANTDM, source: "InstantDM pricing", url: "https://instantdm.com/pricing" },
    { Component: ComparisonInro, page: COMPARE_INRO, source: "Inrō pricing", url: "https://www.inro.social/pricing" },
    { Component: ComparisonCreatorflow, page: COMPARE_CREATORFLOW, source: "CreatorFlow pricing", url: "https://creatorflow.so/pricing" },
    { Component: ComparisonWati, page: COMPARE_WATI, source: "Wati pricing", url: "https://www.wati.io/pricing/" },
    { Component: ComparisonAisensy, page: COMPARE_AISENSY, source: "AiSensy pricing", url: "https://www.aisensy.com/pricing" },
    { Component: ComparisonSpur, page: COMPARE_SPUR, source: "Spur pricing", url: "https://www.spurnow.com/en/pricing" },
    { Component: ComparisonRespondIo, page: COMPARE_RESPOND_IO, source: "respond.io pricing", url: "https://respond.io/pricing" },
  ])("$page.path: a table, the vendor's own pages as sources, and a balanced choice", ({ Component, page, source, url }) => {
    render(<Component />);
    const name = page.competitor as string;
    const table = screen.getByRole("table", { name: `Amplychat and ${name} feature by feature` });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Feature", "Amplychat", name]);
    expect(within(table).getByRole("row", { name: /^How it is priced/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: source })).toHaveAttribute("href", url);
    expect(screen.getByRole("heading", { level: 3, name: `${name} may fit better if` })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Amplychat may fit better if" })).toBeInTheDocument();
    expect(screen.getByText(/check \S+ before you decide/)).toBeInTheDocument();
    // Official vendor pages only: every source is on the vendor's own domain.
    const domain = new URL(url).hostname.replace(/^www\./, "");
    for (const item of page.sources) expect(new URL(item.url).hostname.endsWith(domain), item.url).toBe(true);
    expect(page.related).toContainEqual({ label: "All comparisons", href: COMPARE_PATH });
  });
});

describe("the /compare hub (C-156)", () => {
  it("has its metadata and a sitemap entry", () => {
    expect(compareHubMetadata.alternates?.canonical).toBe(COMPARE_PATH);
    expect(compareHubMetadata).toMatchObject({ openGraph: { url: COMPARE_PATH }, twitter: { card: "summary_large_image" } });
    expect(PUBLIC_PATHS).toContain(COMPARE_PATH);
  });

  it("explains how we compare and lists every comparison and Switch from Manychat in two groups", () => {
    render(<CompareHub />);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 2, name: "How we compare" })).toBeInTheDocument();
    expect(screen.getByText(/Our column is checked against our own code/)).toBeInTheDocument();
    expect(COMPARE_GROUPS.map((group) => group.title)).toEqual(["Instagram DM tools", "WhatsApp platforms"]);
    for (const group of COMPARE_GROUPS) {
      const section = within(screen.getByRole("region", { name: group.title }));
      for (const page of group.pages) expect(section.getByRole("link", { name: page.name })).toHaveAttribute("href", page.path);
    }
    const listed = COMPARE_GROUPS.flatMap((group) => group.pages);
    expect(listed).toContain(SWITCH_PAGE);
    for (const page of GTM_PAGES.filter((item) => item.competitor)) expect(listed).toContain(page);
    // C-168: the four comparisons with an MCP page of the vendor's were last checked on 1 November 2026.
    expect(screen.getAllByText(/^Checked on (29 October|1 November|24 December) 2026$/)).toHaveLength(listed.length);
    expect(screen.getAllByText("Checked on 1 November 2026")).toHaveLength(4);
    expect(screen.getByText(/Product names on these pages are trademarks of their owners/)).toBeInTheDocument();
    const note = within(screen.getByRole("region", { name: "Something out of date?" }));
    expect(note.getByRole("link", { name: SUPPORT_EMAIL })).toHaveAttribute("href", `mailto:${SUPPORT_EMAIL}`);
  });
});

describe("the feature pages", () => {
  it("comment intelligence names what is analysed and its limits", () => {
    render(<FeatureComments />);
    expect(screen.getByRole("heading", { level: 3, name: "Reads every comment" })).toBeInTheDocument();
    // C-163: the limit is a row of the plans table, read from plan-table.json.
    const limits = screen.getByRole("table", { name: "Comment intelligence: limits on each plan" });
    expect(within(limits).getByRole("row", { name: /^Posts with comment intelligence/ })).toHaveTextContent(/Latest 5.*Every post.*Every post/);
  });

  it("the AI inbox explains the three modes and escalation", () => {
    render(<FeatureAiInbox />);
    expect(screen.getByText(/Off, Suggest or Auto for each account/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: "Escalation you can rely on" })).toBeInTheDocument();
  });

  it("publishing no longer lists Facebook Pages as waiting (Meta approved them, 2026-12-17)", () => {
    const { container } = render(<FeaturePublishing />);
    const notYet = within(container.querySelector("#not-yet") as HTMLElement);
    expect(notYet.queryByRole("heading", { level: 3, name: "Facebook Pages" })).toBeNull();
    expect(notYet.queryByText("With Meta's approval")).toBeNull();
  });
});

describe("the pricing page", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "https://api.socialhood.test");
    vi.stubGlobal("IntersectionObserver", IdleObserver);
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("has metadata and a literal five-minute revalidate", async () => {
    vi.stubGlobal("fetch", vi.fn(plansFetch({ detail: "down" }, 503)));
    const metadata = await pricingMetadata();
    expect(metadata.title).toEqual({ absolute: "Amplychat pricing: Free, Creator and Business plans" });
    expect(metadata.alternates?.canonical).toBe("/pricing");
    expect(PUBLIC_PATHS).toContain("/pricing");
    expect(revalidate).toBe(300);
    expect(readFileSync(join(__dirname, "pricing", "page.tsx"), "utf8")).toMatch(/export const revalidate = 300;/);
  });

  it("names the monthly prices from the plan list in the title and description, never typed in", async () => {
    const usd = (amount: number) => ({ amount_minor: amount * 100, currency: "USD", interval: "month" });
    const body = plansFixture({ proPrice: usd(15) });
    body.items = body.items.map((offer) => (offer.plan === "max" ? { ...offer, price: usd(30), available: true } : offer));
    vi.stubGlobal("fetch", vi.fn(plansFetch(body)));
    const metadata = await pricingMetadata();
    expect(metadata.title).toEqual({ absolute: "Amplychat pricing: Free, Creator $15, Business $30 a month" });
    expect(metadata.description).toMatch(/Creator at \$15 and Business at \$30 a month/);
    // In the default fixture Business is not on sale, so neither price is named.
    vi.stubGlobal("fetch", vi.fn(plansFetch(plansFixture())));
    expect((await pricingMetadata()).title).toEqual({ absolute: "Amplychat pricing: Free, Creator and Business plans" });
  });

  it("shows Dodo's price with the new entitlements and the full limits table", async () => {
    vi.stubGlobal("fetch", vi.fn(plansFetch(plansFixture())));
    render(await PricingPage());
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1, name: "Amplychat pricing" })).toBeInTheDocument();
    expect(screen.getByText("Start free, upgrade when you grow")).toBeInTheDocument();
    const pro = within(screen.getByRole("heading", { level: 2, name: "Creator" }).closest("li") as HTMLElement);
    expect(pro.getByText("₹999")).toBeInTheDocument();
    expect(pro.getByText("2 team members")).toBeInTheDocument();
    expect(pro.getByText("100 scheduled posts a month")).toBeInTheDocument();
    // API keys and Zapier are on Business and Agency.
    expect(pro.queryByText("Public API and Zapier")).toBeNull();
    const business = within(screen.getByRole("heading", { level: 2, name: "Business" }).closest("li") as HTMLElement);
    expect(business.getByText("Public API and Zapier")).toBeInTheDocument();
    expect(business.getByText("3 team members")).toBeInTheDocument();
    expect(screen.getByTestId("plan-agency")).toHaveTextContent("Contact us");

    const broadcasts = screen.getByRole("row", { name: /WhatsApp broadcast recipients a month/ });
    expect(broadcasts).toHaveTextContent("Not included");
    expect(broadcasts).toHaveTextContent("2,500");
    expect(broadcasts).toHaveTextContent("25,000"); // Agency (C-174)
    expect(broadcasts).toHaveTextContent(/Coming soon: broadcasts open after our review of consent rules/);
    expect(screen.getByRole("row", { name: /Remove Powered by Amplychat/ })).toHaveTextContent("Not included");
    expect(screen.getByText(/Catalogue and sequence limits are our current proposals and may change/)).toBeInTheDocument();
  });

  it("without the API it still lists the limits and no price", async () => {
    vi.stubGlobal("fetch", vi.fn(plansFetch({ detail: "down" }, 503)));
    const { container } = render(await PricingPage());
    // No real price, only the planned ones (never an offer in structured data).
    expect(screen.getByTestId("planned-price-pro")).toHaveTextContent(/^\$15 a month/);
    expect(screen.getByTestId("planned-price-max")).toHaveTextContent(/^\$30 a month/);
    expect(screen.getByRole("table", { name: "Accounts and team" })).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/₹\s?\d/);
  });
});
