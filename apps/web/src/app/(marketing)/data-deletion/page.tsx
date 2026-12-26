import { Building2, KeyRound, type LucideIcon, Mail, Unplug } from "lucide-react";
import createClient from "openapi-fetch";
import type { paths } from "@socialhood/api-client";
import Link from "next/link";

import type { ReactNode } from "react";

import { BreadcrumbJsonLd } from "@/components/marketing/JsonLd";
import { Ico } from "@/components/marketing/landing/Ico";
import { LegalFacts } from "@/components/marketing/legal/LegalPage";
import { Container } from "@/components/marketing/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { DataDeletionStatus } from "@/lib/api/types";
import { SUPPORT_EMAIL } from "@/lib/copy";
import { SITE_NAME } from "@/lib/marketing/site";
import { pageMetadata } from "@/lib/marketing/seo";
import { cn } from "@/lib/utils";
import { READING } from "@/styles/tokens";

export const metadata = pageMetadata({
  title: "Data deletion",
  description: `How to delete your data from ${SITE_NAME}, and the status of a data deletion request made through Instagram or Facebook.`,
  path: "/data-deletion",
});

const STATUS_COPY: Record<DataDeletionStatus["status"], { title: string; body: string }> = {
  received: {
    title: "Request received",
    body: "We have your request and will delete the data we hold for your account shortly.",
  },
  processing: {
    title: "Deleting your data",
    body: "We have disconnected your account and are deleting the data we hold for it.",
  },
  completed: {
    title: "Data deleted",
    body: "We have disconnected your account and deleted the data we held for it: its conversations, messages, comments, contacts, posts and automations.",
  },
  failed: {
    title: "Still deleting your data",
    body: "Part of the deletion didn't finish on the first try. We are retrying it automatically; check back soon.",
  },
};

async function lookup(code: string): Promise<DataDeletionStatus | null> {
  const api = createClient<paths>({ baseUrl: process.env.NEXT_PUBLIC_API_BASE_URL });
  try {
    const { data } = await api.GET("/v1/data-deletion/{code}", {
      params: { path: { code } },
      cache: "no-store",
    });
    return data ?? null;
  } catch {
    return null;
  }
}

/** One way to delete data: an icon card in the list (C-159: the site's card), its lead-in in `fg`. */
function Option({ icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <li className="fcard">
      <Ico icon={icon} />
      <p className={cn(READING, "text-fg-secondary")}>{children}</p>
    </li>
  );
}

function HowToDelete({ heading: Heading }: { heading: "h1" | "h2" }) {
  return (
    <section aria-labelledby="how-to-delete" className="mt-2">
      <Heading id="how-to-delete" className={Heading === "h1" ? "h-page" : "h-sec"}>
        {Heading === "h1" ? "Delete your data" : "How to delete your data"}
      </Heading>
      <ol data-legal-prose="" className="fgrid ddel-options mt-6">
        <Option icon={Building2}>
          <strong className="text-fg">Workspace owners</strong>: delete the workspace in Settings → Workspace. Everything
          stops at once, and the workspace&apos;s data, including uploaded media, is permanently removed within 24 hours.
        </Option>
        <Option icon={Unplug}>
          <strong className="text-fg">Owners and admins, for one account</strong>: in Connections, use
          Delete account and data (in the account&apos;s ⋯ menu; it disconnects the account first if needed). The account&apos;s
          conversations, messages, comments, contacts, posts and automations are permanently deleted 15 days later (within 7 days
          for a YouTube channel),
          unless you reconnect the account before then; the workspace&apos;s knowledge, settings and billing stay.
        </Option>
        <Option icon={KeyRound}>
          <strong className="text-fg">Removed {SITE_NAME} in Instagram or Facebook?</strong> If you asked Meta to delete
          your data, it gives you a confirmation code and a link to this page. Enter the code below to see how your request
          is going. Deletion finishes within 24 hours.
        </Option>
        <Option icon={Mail}>
          <strong className="text-fg">Anyone else</strong>, including people who messaged or commented on a business that
          uses {SITE_NAME}: email{" "}
          <a href={`mailto:${SUPPORT_EMAIL}`} className="font-medium text-brand-fg underline underline-offset-4">
            {SUPPORT_EMAIL}
          </a>
          .
        </Option>
      </ol>
      <p className="mt-4 text-sm text-fg-secondary">
        What each option deletes, and what we keep, is in our{" "}
        <Link href="/privacy#deleting" className="font-medium text-brand-fg underline underline-offset-4">
          Privacy Policy
        </Link>
        .
      </p>
    </section>
  );
}

/**
 * A plain GET form, so it works before (and without) JavaScript. The hint is named on the input
 * in the server HTML too: Field links its descriptions only once it has hydrated.
 */
function CheckStatus({ code }: { code?: string }) {
  return (
    <Card padding="roomy" className="mt-10">
      <form action="/data-deletion" method="get">
        <Field id="code">
          <FieldLabel>Check a request</FieldLabel>
          <FieldDescription id="code-hint">The confirmation code Instagram or Facebook showed you.</FieldDescription>
          <div className="mt-1.5 flex flex-col gap-2 sm:flex-row">
            <Input
              name="code"
              size="xl"
              defaultValue={code}
              required
              autoComplete="off"
              spellCheck={false}
              aria-describedby="code-hint"
              className="flex-1 font-mono"
            />
            <Button type="submit" size="xl">
              Check status
            </Button>
          </div>
        </Field>
      </form>
    </Card>
  );
}

/**
 * F-16: the status URL Meta shows after a data-deletion request, and the public "how to delete
 * your data" page the footer links to. The confirmation code is the only key, and the page shows
 * nothing about the account beyond the request's state.
 */
export default async function DataDeletionPage({
  searchParams,
}: {
  searchParams: Promise<{ code?: string }>;
}) {
  const { code } = await searchParams;
  const given = typeof code === "string" && code.trim() !== "";
  const valid = given && /^[\w-]{8,64}$/.test(code);
  const request = valid ? await lookup(code) : null;
  const copy = request ? STATUS_COPY[request.status] : null;

  return (
    <main id="main" tabIndex={-1} className="ddel flex-1 outline-none">
      <BreadcrumbJsonLd name="Data deletion" path="/data-deletion" />
      <Container className="max-w-5xl py-12 sm:py-16">
        {given ? (
          <div className="mb-12 flex flex-col items-start gap-3">
            {copy && request ? (
              <>
                <h1 className="h-page">{copy.title}</h1>
                <p className="text-sm text-fg-secondary">{copy.body}</p>
                <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
                  <dt className="text-fg-secondary">Confirmation code</dt>
                  <dd className="font-mono break-all">{request.confirmation_code}</dd>
                  <dt className="text-fg-secondary">Requested</dt>
                  <dd>{new Date(request.created_at).toUTCString()}</dd>
                  {request.completed_at ? (
                    <>
                      <dt className="text-fg-secondary">Completed</dt>
                      <dd>{new Date(request.completed_at).toUTCString()}</dd>
                    </>
                  ) : null}
                </dl>
              </>
            ) : (
              <>
                <h1 className="h-page">Request not found</h1>
                <p className="text-sm text-fg-secondary">
                  Check the link from Instagram or Facebook, or email {SUPPORT_EMAIL} with your confirmation code.
                </p>
              </>
            )}
          </div>
        ) : null}
        <HowToDelete heading={given ? "h2" : "h1"} />
        <CheckStatus code={given ? code : undefined} />
        <section aria-labelledby="who-we-are" className="mt-10">
          <h2 id="who-we-are" className="h-sec">
            Who runs {SITE_NAME}
          </h2>
          <LegalFacts />
        </section>
      </Container>
    </main>
  );
}
