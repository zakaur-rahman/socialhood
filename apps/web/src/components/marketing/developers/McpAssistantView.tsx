import type { Route } from "next";
import Link from "next/link";
import { ArrowRight, MessageSquareQuote } from "lucide-react";

import { clientGuides } from "@/lib/marketing/connect-ai";
import { PRICING_PATH } from "@/lib/marketing/gtm-pages";
import { CONFIRM_LINE, MCP_API_KEY_PATH, MCP_PAGE_PATH, MCP_SETUP_PATH } from "@/lib/marketing/mcp-page";
import type { AssistantPage } from "@/lib/marketing/mcp-assistants";
import { faqPageJsonLd } from "@/lib/marketing/seo";
import { SIGN_UP_PATH, absoluteUrl, appUrl, siteUrl } from "@/lib/marketing/site";

import { Faq } from "../Faq";
import { FinalCta } from "../FinalCta";
import { RelatedCards } from "../GtmPageView";
import { BreadcrumbJsonLd, JsonLd } from "../JsonLd";
import { CtaLink, SECTION_EYEBROW } from "../primitives";

/** GR-50: /mcp/claude and /mcp/chatgpt. Words are lib/marketing/mcp-assistants.ts; steps are connect-ai.ts's. Static. */
export function McpAssistantView({ page, apiBase }: { page: AssistantPage; apiBase?: string }) {
  const guide = clientGuides(apiBase === undefined ? undefined : `${apiBase.replace(/\/+$/, "")}/mcp`).find((g) => g.id === page.guideId);
  return (
    <main id="main" tabIndex={-1} className="pp cx mx flex-1 outline-none">
      <BreadcrumbJsonLd name={page.h1} path={page.path} />
      <JsonLd data={{ "@context": "https://schema.org", ...faqPageJsonLd(page.faq, siteUrl(), `${absoluteUrl(page.path, siteUrl())}#faq`) }} />
      <section className="page-head pp-head">
        <div className="wrap">
          <p className={SECTION_EYEBROW}>MCP</p>
          <h1 className="h-page">{page.h1}</h1>
          <p className="lede">{page.lede}</p>
          <div className="ctas pp-ctas">
            <CtaLink href={appUrl(SIGN_UP_PATH)} prefetch={false}>
              Start free <ArrowRight className="size-4" aria-hidden />
            </CtaLink>
            <CtaLink href={MCP_SETUP_PATH} variant="secondary">
              Full setup guide
            </CtaLink>
          </div>
        </div>
      </section>

      <section id="ask" aria-labelledby="ask-title" className="band scroll-mt-24">
        <div className="wrap">
          <h2 id="ask-title" className="h-sec">
            What you can ask {page.name}
          </h2>
          <ul className="mx-asks after-head">
            {page.asks.map((ask) => (
              <li key={ask.prompt} className="mx-ask">
                <MessageSquareQuote className="mx-ask-ico" aria-hidden />
                <blockquote>{ask.prompt}</blockquote>
                <p>{ask.result}</p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section id="connect" aria-labelledby="connect-title" className="band pp-steps scroll-mt-24">
        <div className="wrap">
          <div className="split-head">
            <h2 id="connect-title" className="h-sec">
              Connect {page.name}
            </h2>
            <p className="lede">{guide?.who}</p>
          </div>
          <ol className="mx-steps after-head">
            {guide?.steps.map((step) => (
              <li key={step.text} className="gcard">
                <p>{step.text}</p>
                {step.code ? <pre className="cx-code"><code>{step.code}</code></pre> : null}
              </li>
            ))}
          </ol>
          {guide?.note ? <p className="cx-note">{guide.note}</p> : null}
          <ul className="cx-note">
            {page.extraSteps.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
          <p className="cx-note">
            <Link href={MCP_SETUP_PATH as Route}>Open the full setup guide</Link>, or <Link href={MCP_API_KEY_PATH as Route}>connect with an API key</Link>.
          </p>
        </div>
      </section>

      <section id="limits" aria-labelledby="limits-title" className="band scroll-mt-24">
        <div className="wrap">
          <div className="split-head">
            <h2 id="limits-title" className="h-sec">
              What it can&apos;t do, and how it stays safe
            </h2>
            <p className="lede">{CONFIRM_LINE}</p>
          </div>
          <ul className="cx-note after-head">
            {page.limits.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </div>
      </section>

      <Faq items={page.faq} id="faq" lede={`Short answers about using Amplychat in ${page.name}.`} allLink={false} />

      <RelatedCards
        links={[
          { label: "What Amplychat does in your AI app", href: MCP_PAGE_PATH },
          { label: "Set up your AI app", href: MCP_SETUP_PATH },
          { label: "Connect with an API key", href: MCP_API_KEY_PATH },
          { label: "Pricing", href: PRICING_PATH },
        ]}
      />
      <FinalCta />
    </main>
  );
}
