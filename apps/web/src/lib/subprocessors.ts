/**
 * The one list of the service providers that process personal data for Amplychat (C-156). The
 * subprocessors page renders it in full, the privacy policy links to it, and the DPA's Annex 3 points
 * to it, so there is one source of truth. Change it here, bump `LEGAL_DOCUMENTS.subprocessors`'s
 * date, and email customers before a new provider starts (the DPA's notice promise).
 *
 * Grounded in the code and infra, not the providers' marketing: AWS (Mumbai, ap-south-1) runs the
 * site, API, Postgres, Valkey and the nightly backups, and Amazon Bedrock runs the AI features
 * (Kimi K2.5 and Titan Text Embeddings, with cross-region inference), media/cloudinary.py, Clerk (web auth),
 * Resend (email), Sentry (server errors only, EU region, on since 2026-12-17; off without a DSN:
 * C-149), PostHog (EU, product analytics and error tracking in the app only, C-225), Dodo (merchant of record,
 * billing off: C-149). Locations are each provider's default region, not read from our dashboards;
 * the owner should confirm them (C-144, C-156). Not reviewed by a lawyer.
 */

export type Subprocessor = {
  name: string;
  purpose: string;
  data: string;
  location: string;
  /** The provider's data processing terms, or its privacy policy when no public DPA page exists. */
  terms: { label: string; href: string };
  /** A short note shown under the purpose, e.g. "Only when error tracking is on". */
  note?: string;
};

export const SUBPROCESSORS: readonly Subprocessor[] = [
  {
    name: "Amazon Web Services (AWS)",
    purpose:
      "Hosts the website, the app, our API, database and background jobs, and our database backups. Also runs our AI features on Amazon Bedrock: message and comment analysis, suggested and automatic replies, summaries, captions, knowledge base search and Ask",
    data: "All data in the service, including the text an AI task needs: messages, comments, knowledge base passages and questions",
    location: "India (Mumbai). Some AI requests may be processed in other AWS Asia Pacific regions",
    terms: { label: "AWS Data Processing Addendum", href: "https://d1.awsstatic.com/legal/aws-dpa/aws-dpa.pdf" },
  },
  {
    name: "Clerk",
    purpose: "Sign-up, sign-in and sessions, with bot protection by Cloudflare",
    data: "Name, email address, profile photo, sign-in activity and IP address",
    location: "United States",
    terms: { label: "Clerk DPA", href: "https://clerk.com/legal/dpa" },
  },
  {
    name: "Cloudinary",
    purpose: "Stores and delivers photos, videos and files",
    data: "Photos, videos and files you upload, and those received or sent in messages",
    location: "United States, with a worldwide delivery network",
    terms: { label: "Cloudinary privacy policy", href: "https://cloudinary.com/privacy" },
  },
  {
    name: "Resend",
    purpose: "Sends our emails: invitations, notifications and the weekly digest",
    data: "Email addresses and the content of those emails",
    location: "United States",
    terms: { label: "Resend DPA", href: "https://resend.com/legal/dpa" },
  },
  {
    name: "Sentry",
    purpose: "Error tracking for our servers (the API and background jobs)",
    data: "Technical error reports, with message text, email addresses, tokens, cookies and request bodies removed before they are sent",
    location: "European Union (Germany)",
    terms: { label: "Sentry DPA", href: "https://sentry.io/legal/dpa/" },
    note: "Only while error tracking is turned on.",
  },
  {
    name: "PostHog",
    purpose:
      "Product analytics and error tracking inside the app (C-225): which pages and buttons are used, errors and failed actions, and session replays with every piece of text and every input hidden",
    data: "Your account ID, your workspace ID and plan, pages visited, clicks, browser and device type, error reports (with email addresses and tokens removed) and replays of the page layout. No message, comment, name, email address or phone number, and no cookies",
    location: "European Union (Frankfurt)",
    terms: { label: "PostHog DPA", href: "https://posthog.com/dpa" },
    note: "Only in the signed-in app, never on the public website.",
  },
  {
    name: "Umami",
    purpose: "Visit counts on the public website, without cookies (C-194)",
    data: "The page, the referring site, browser and device type, and the country worked out from the IP address, which isn't stored. Only for visitors of amplychat.com, never app or customer data",
    location: "The region chosen for our Umami Cloud account (EU or United States)",
    terms: { label: "Umami privacy policy", href: "https://umami.is/privacy" },
  },
];
