import { afterEach, describe, expect, it, vi } from "vitest";

import { LEGAL } from "@/lib/legal";
import { GLOSSARY } from "@/lib/marketing/glossary";
import { GUIDES, guidesUpdated } from "@/lib/marketing/guides";
import { llmsText } from "@/lib/marketing/llms";
import { FAQ, FAQ_ALL } from "@/lib/marketing/faq";
import { breadcrumbJsonLd, breadcrumbTrailJsonLd, organizationJsonLd, pageMetadata, uniqueFaq, verificationMetadata } from "@/lib/marketing/seo";
import { FOR_BUSINESSES, FOR_CREATORS } from "@/lib/marketing/solutions";
import {
  DEFAULT_SITE_URL,
  OG_IMAGE,
  PUBLIC_PATHS,
  SITE_DESCRIPTION,
  SITE_NAME,
  SITE_TAGLINE,
  SITE_TITLE_LINE,
  siteUrl,
} from "@/lib/marketing/site";

import { metadata as accessibility } from "./(marketing)/accessibility/page";
import { metadata as cookies } from "./(marketing)/cookies/page";
import { metadata as dpa } from "./(marketing)/dpa/page";
import { metadata as privacy } from "./(marketing)/privacy/page";
import { metadata as refunds } from "./(marketing)/refunds/page";
import { metadata as shipping } from "./(marketing)/shipping/page";
import { metadata as subprocessors } from "./(marketing)/subprocessors/page";
import { metadata as terms } from "./(marketing)/terms/page";
import robots from "./robots";
import sitemap from "./sitemap";

describe("page metadata", () => {
  it("each legal page has its title, description, canonical path and the share image", () => {
    for (const [metadata, title, path] of [
      [privacy, "Privacy Policy", "/privacy"],
      [terms, "Terms of Service", "/terms"],
      [refunds, "Refund and Cancellation Policy", "/refunds"],
      [shipping, "Shipping and Delivery Policy", "/shipping"],
      [subprocessors, "Subprocessors", "/subprocessors"],
      [cookies, "Cookies and Storage", "/cookies"],
      [dpa, "Data Processing Agreement", "/dpa"],
      [accessibility, "Accessibility Statement", "/accessibility"],
    ] as const) {
      expect(metadata.title).toBe(title);
      expect(metadata.description).toBeTruthy();
      expect(metadata.alternates?.canonical).toBe(path);
      expect(metadata.openGraph).toMatchObject({ url: path, title: `${title} · Amplychat`, images: [expect.objectContaining({ url: "/og.png" })] });
      expect(metadata.twitter).toMatchObject({ card: "summary_large_image", images: [expect.objectContaining({ url: "/og.png" })] });
    }
  });

  it("a title that already names the product isn't suffixed with it again (C-162)", () => {
    const metadata = pageMetadata({ title: "Amplychat vs Manychat", description: "d", path: "/compare/manychat" });
    expect(metadata.title).toEqual({ absolute: "Amplychat vs Manychat" });
    expect(metadata.openGraph).toMatchObject({ title: "Amplychat vs Manychat" });
    expect(pageMetadata({ title: "Pricing", description: "d", path: "/pricing" }).title).toBe("Pricing");
  });

  it("the landing page names itself in full", () => {
    expect(pageMetadata({ title: "Amplychat · X", description: "d", path: "/", absoluteTitle: true }).title).toEqual({
      absolute: "Amplychat · X",
    });
  });
});

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("site URL", () => {
  it("comes from NEXT_PUBLIC_SITE_URL, as an origin", () => {
    expect(siteUrl("https://www.amplychat.com/some/path/")).toBe("https://www.amplychat.com");
  });

  it("defaults to the apex domain, the canonical origin (C-142)", () => {
    expect(DEFAULT_SITE_URL).toBe("https://amplychat.com");
  });

  it("falls back when unset or not a URL", () => {
    expect(siteUrl(undefined)).toBe(DEFAULT_SITE_URL);
    expect(siteUrl("socialhood")).toBe(DEFAULT_SITE_URL);
    expect(siteUrl("javascript:alert(1)")).toBe(DEFAULT_SITE_URL);
  });
});

describe("/sitemap.xml", () => {
  it("lists the marketing and legal pages at the site URL", () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://socialhood.example");
    const entries = sitemap();
    expect(entries.map((entry) => entry.url)).toEqual([
      "https://socialhood.example/",
      "https://socialhood.example/pricing",
      "https://socialhood.example/switch-from-manychat",
      "https://socialhood.example/compare/manychat",
      "https://socialhood.example/compare/interakt",
      "https://socialhood.example/compare",
      "https://socialhood.example/compare/linkdm",
      "https://socialhood.example/compare/instantdm",
      "https://socialhood.example/compare/inro",
      "https://socialhood.example/compare/creatorflow",
      "https://socialhood.example/compare/wati",
      "https://socialhood.example/compare/aisensy",
      "https://socialhood.example/compare/spur",
      "https://socialhood.example/compare/respond-io",
      "https://socialhood.example/features/comment-intelligence",
      "https://socialhood.example/features/ai-inbox",
      "https://socialhood.example/features/publishing",
      "https://socialhood.example/privacy",
      "https://socialhood.example/terms",
      "https://socialhood.example/refunds",
      "https://socialhood.example/shipping",
      "https://socialhood.example/data-deletion",
      "https://socialhood.example/contact",
      "https://socialhood.example/developers/api",
      "https://socialhood.example/developers/mcp",
      "https://socialhood.example/developers/mcp/api-key",
      "https://socialhood.example/mcp",
      "https://socialhood.example/mcp/claude",
      "https://socialhood.example/mcp/chatgpt",
      "https://socialhood.example/security",
      "https://socialhood.example/guides",
      "https://socialhood.example/for-creators",
      "https://socialhood.example/for-businesses",
      "https://socialhood.example/safety",
      "https://socialhood.example/changelog",
      "https://socialhood.example/ai-info",
      "https://socialhood.example/subprocessors",
      "https://socialhood.example/cookies",
      "https://socialhood.example/dpa",
      "https://socialhood.example/accessibility",
      "https://socialhood.example/faq",
      "https://socialhood.example/how-it-works",
      "https://socialhood.example/features",
      // C-163 (auto)
      "https://socialhood.example/automations",
      "https://socialhood.example/instagram/comment-to-dm",
      "https://socialhood.example/instagram/story-replies",
      "https://socialhood.example/instagram/dm-keywords",
      "https://socialhood.example/instagram/conversation-starters",
      "https://socialhood.example/whatsapp",
      "https://socialhood.example/whatsapp/auto-reply",
      "https://socialhood.example/website-chat",
      // C-163 (gloss)
      "https://socialhood.example/glossary",
      "https://socialhood.example/compare/manychat-alternatives",
      ...GUIDES.map((guide) => `https://socialhood.example/guides/${guide.slug}`),
      ...GLOSSARY.map((term) => `https://socialhood.example/glossary/${term.slug}`),
    ]);
    // C-153: the index takes the newest guide's date, each guide its own updated date.
    expect(entries.find((entry) => entry.url.endsWith("/guides"))?.lastModified).toBe(guidesUpdated());
    for (const guide of GUIDES) {
      expect(entries.find((entry) => entry.url.endsWith(`/guides/${guide.slug}`))?.lastModified).toBe(guide.updated);
    }
    expect(entries.find((entry) => entry.url.endsWith("/privacy"))?.lastModified).toBe("2026-12-26");
    expect(entries.find((entry) => entry.url.endsWith("/terms"))?.lastModified).toBe("2026-12-26");
    // Every page has an ISO date, never a build time.
    for (const entry of entries) expect(entry.lastModified, entry.url).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(entries.some((entry) => /\/(app|w|sign-in|unsubscribe)\b/.test(entry.url))).toBe(false);
  });

  it("uses the fallback origin without the env", () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "");
    expect(sitemap()[0].url).toBe(`${DEFAULT_SITE_URL}/`);
  });
});

describe("/robots.txt", () => {
  it("allows the site, keeps crawlers out of the app, auth, unsubscribe links, dev pages and /api, and names the sitemap", () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://socialhood.example");
    const result = robots();
    const rules = Array.isArray(result.rules) ? result.rules : [result.rules];
    expect(rules).toEqual([
      { userAgent: "*", allow: "/", disallow: ["/app$", "/app/", "/w/", "/sign-in", "/sign-up", "/unsubscribe", "/dev/", "/api/"] },
    ]);
    // No public page is disallowed by mistake ("/app$" must not catch /apple-icon.png either).
    const blocked = (path: string) =>
      rules[0].disallow?.length &&
      [rules[0].disallow].flat().some((rule) => (rule.endsWith("$") ? path === rule.slice(0, -1) : path.startsWith(rule)));
    for (const path of [...PUBLIC_PATHS, "/apple-icon.png", "/llms.txt"]) expect(blocked(path), path).toBe(false);
    expect(result.sitemap).toBe("https://socialhood.example/sitemap.xml");
  });
});

describe("verification tags (C-142)", () => {
  it("are left out when no env var is set", () => {
    expect(verificationMetadata({})).toBeUndefined();
    expect(verificationMetadata({ NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION: "  " })).toBeUndefined();
  });

  it("render Google's, Bing's and Meta's tags from their env vars", () => {
    expect(
      verificationMetadata({
        NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION: "g-token",
        NEXT_PUBLIC_BING_SITE_VERIFICATION: "b-token",
        NEXT_PUBLIC_FACEBOOK_DOMAIN_VERIFICATION: "f-token",
      }),
    ).toEqual({ google: "g-token", other: { "msvalidate.01": "b-token", "facebook-domain-verification": "f-token" } });
    expect(verificationMetadata({ NEXT_PUBLIC_FACEBOOK_DOMAIN_VERIFICATION: "f-token" })).toEqual({
      other: { "facebook-domain-verification": "f-token" },
    });
  });
});

describe("structured data (C-142)", () => {
  it("the Organization names the product, the registered entity, the logo and the support address", () => {
    const org = organizationJsonLd("https://socialhood.example");
    expect(org).toMatchObject({
      "@type": "Organization",
      "@id": "https://socialhood.example/#organization",
      name: "Amplychat",
      url: "https://socialhood.example/",
      logo: { "@type": "ImageObject", url: "https://socialhood.example/icons/icon-512.png", width: 512, height: 512 },
      email: "support@amplychat.com",
      contactPoint: { "@type": "ContactPoint", contactType: "customer support", email: "support@amplychat.com" },
    });
    if (LEGAL.entityName) expect(org.legalName).toBe(LEGAL.entityName.trim());
    // The owner keeps the location out of the site-wide data (2026-10-31): no postal address at all.
    expect(org).not.toHaveProperty("address");
    expect(JSON.stringify(org)).not.toMatch(/Bihar/);
    // sameAs lists the business's own live profiles, and nothing else (owner, 2026-10-31).
    expect(org.sameAs).toEqual(["https://www.instagram.com/amplychat_67/", "https://www.facebook.com/profile.php?id=61595928331470"]);
    expect(org).not.toHaveProperty("aggregateRating");
  });

  it("a question is marked up as FAQPage on one page only: /faq has the shared ones (C-162)", () => {
    expect(uniqueFaq(FAQ, FAQ_ALL)).toEqual([]);
    const marked = [...FAQ_ALL, ...uniqueFaq(FOR_CREATORS.faq, FAQ_ALL), ...uniqueFaq(FOR_BUSINESSES.faq, FAQ_ALL)].map((item) => item.question);
    expect(new Set(marked).size).toBe(marked.length);
  });

  it("a guide's breadcrumb goes Home, Guides, then the guide (C-153)", () => {
    expect(
      breadcrumbTrailJsonLd(
        [
          { name: "Guides", path: "/guides" },
          { name: "A guide", path: "/guides/a-guide" },
        ],
        "https://socialhood.example",
      ),
    ).toMatchObject({
      itemListElement: [
        { position: 1, item: "https://socialhood.example/" },
        { position: 2, name: "Guides", item: "https://socialhood.example/guides" },
        { position: 3, name: "A guide", item: "https://socialhood.example/guides/a-guide" },
      ],
    });
  });

  it("a breadcrumb goes Home, then the page", () => {
    expect(breadcrumbJsonLd("Pricing", "/pricing", "https://socialhood.example")).toEqual({
      "@context": "https://schema.org",
      "@type": "BreadcrumbList",
      itemListElement: [
        { "@type": "ListItem", position: 1, name: "Home", item: "https://socialhood.example/" },
        { "@type": "ListItem", position: 2, name: "Pricing", item: "https://socialhood.example/pricing" },
      ],
    });
  });
});

describe("/llms.txt", () => {
  it("describes the product and links every public page at the site URL", () => {
    const text = llmsText("https://socialhood.example");
    expect(text.startsWith("# Amplychat\n")).toBe(true);
    for (const path of PUBLIC_PATHS) expect(text, path).toContain(`(https://socialhood.example${path === "/" ? "/" : path})`);
    for (const guide of GUIDES) expect(text, guide.slug).toContain(`(https://socialhood.example/guides/${guide.slug})`);
    for (const term of GLOSSARY) expect(text, term.slug).toContain(`(https://socialhood.example/glossary/${term.slug})`);
    expect(text).not.toMatch(/undefined|null/);
  });
});

describe("one English site, no Hinglish page (C-155)", () => {
  it("page metadata names only the canonical path, with no hreflang alternates or other locale", () => {
    const metadata = pageMetadata({ title: "Amplychat · X", description: "d", path: "/", absoluteTitle: true });
    expect(metadata.alternates).toEqual({ canonical: "/" });
    expect(metadata.openGraph).not.toHaveProperty("locale");
  });

  it("the sitemap, llms.txt and the guides leave out /hi and the Hinglish guide", () => {
    vi.stubEnv("NEXT_PUBLIC_SITE_URL", "https://socialhood.example");
    const entries = sitemap();
    expect(entries.filter((entry) => entry.alternates)).toEqual([]);
    expect(entries.some((entry) => /\/hi$|hinglish/.test(entry.url))).toBe(false);
    expect(llmsText("https://socialhood.example")).not.toMatch(/\/hi\b|hinglish|hindi|india/i);
    expect(GUIDES.some((guide) => guide.slug === "replying-in-hinglish")).toBe(false);
  });
});

describe("the positioning line (C-157)", () => {
  it("names Instagram, WhatsApp and website chat in the title, description, tagline, share alt, JSON-LD and llms.txt", () => {
    expect(SITE_TAGLINE).toMatch(/Instagram, Facebook, WhatsApp, Telegram and website chat/);
    expect(SITE_TITLE_LINE).toMatch(/Instagram, WhatsApp and Facebook/);
    expect(`${SITE_NAME} · ${SITE_TITLE_LINE}`.length).toBeLessThanOrEqual(60);
    expect(SITE_DESCRIPTION).toMatch(/Instagram DMs and comments, Facebook, WhatsApp, Telegram and website chat/);
    expect(SITE_DESCRIPTION).toMatch(/comment-to-DM/);
    expect(SITE_DESCRIPTION.length).toBeLessThanOrEqual(160);
    expect(OG_IMAGE.alt).toMatch(/Every DM\. Every comment\. One inbox\./);
    expect(OG_IMAGE.alt).toMatch(/website chat/);
    expect(OG_IMAGE).toMatchObject({ url: "/og.png", width: 1200, height: 630 });
    const llms = llmsText("https://socialhood.example");
    expect(llms).toContain(SITE_DESCRIPTION);
    expect(llms).toMatch(/website chat/);
  });
});
