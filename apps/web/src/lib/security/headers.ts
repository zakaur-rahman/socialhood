/**
 * SEC-11: the web app's response headers, applied to every route by next.config.ts.
 *
 * The CSP allows only the app itself, Clerk (its Frontend API, images and bot protection; its
 * telemetry is off, P-8), Cloudinary (uploads and delivery), Instagram's and Facebook's CDNs
 * (profile pictures and platform media), Meta's SDK (WhatsApp Embedded Signup), Sentry (the DSN's host), Umami (the
 * public site's cookieless visit counts, C-194) and the API.
 * Hosts that depend on the environment are read from the NEXT_PUBLIC_* variables at build time.
 *
 * Meta's SDK is allowed app-wide although only Connections loads it: a CSP belongs to
 * the document, and App Router navigations keep the document, so a per-page CSP would block the
 * SDK after an in-app navigation. Scripts keep 'unsafe-inline' because Next.js bootstraps with
 * inline scripts; a nonce would make every page dynamic. Nothing renders user or model content as
 * HTML (React escapes it), which is what the CSP backs up. Styles keep 'unsafe-inline' because
 * Clerk's components and React's style props set inline styles (Clerk documents it).
 *
 * Production Clerk (C-143): the Frontend API is clerk.amplychat.com, which the live publishable key
 * encodes, so it follows the key; the accounts.amplychat.com Account Portal is only navigated to,
 * never loaded into our pages, so it needs no CSP entry.
 */

// Umami's hosts (lib/analytics.ts), written here because next.config.ts loads this file and it must
// import nothing; security.test.tsx holds the two in step.
const UMAMI_SCRIPT_ORIGIN = "https://cloud.umami.is";
const UMAMI_COLLECTOR = "https://gateway.umami.is";
// PostHog EU's hosts (lib/posthog.ts), for the same reason; security.test.tsx holds them in step.
const POSTHOG_INGEST_HOST = "https://eu.i.posthog.com";
const POSTHOG_ASSETS_HOST = "https://eu-assets.i.posthog.com";

type Env = Record<string, string | undefined>;

/** "https://host[:port]" of a URL, or null when it isn't one. */
export function originOf(value: string | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.origin : null;
  } catch {
    return null;
  }
}

/** Clerk's Frontend API host, which the publishable key encodes: pk_{env}_{base64("host$")}. */
export function clerkFrontendApi(publishableKey: string | undefined): string | null {
  const encoded = publishableKey?.split("_")[2];
  if (!encoded) return null;
  try {
    const host = atob(encoded).replace(/\$$/, "");
    return /^[a-z0-9.-]+$/i.test(host) ? `https://${host}` : null;
  } catch {
    return null;
  }
}

/**
 * Whether a production build is served over https, for `upgrade-insecure-requests`: every origin
 * the build was given (the API, the site, the app's own host) is https and there is at least one,
 * or it is a Vercel build (always https). The website-only build on the VM (C-145) has no API but
 * its site and app URLs are https (C-148); a local production build (the e2e stack, a two-host
 * test on http://localhost) has http origins or none.
 */
export function servedOverHttps(env: Env): boolean {
  if (env.VERCEL === "1") return true;
  const origins = [env.NEXT_PUBLIC_API_BASE_URL, env.NEXT_PUBLIC_SITE_URL, env.NEXT_PUBLIC_APP_URL]
    .map(originOf)
    .filter((origin): origin is string => origin !== null);
  return origins.length > 0 && origins.every((origin) => origin.startsWith("https://"));
}

export function contentSecurityPolicy(env: Env): string {
  const dev = env.NODE_ENV !== "production";
  const api = originOf(env.NEXT_PUBLIC_API_BASE_URL);
  const clerk = clerkFrontendApi(env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY);
  const sentry = originOf(env.NEXT_PUBLIC_SENTRY_DSN);
  const clerkProtect = "https://*.protect.clerk.com";
  const platformMedia = ["https://*.cdninstagram.com", "https://*.fbcdn.net", "https://*.fbsbx.com"];

  const directives: Record<string, (string | null | false)[]> = {
    "default-src": ["'self'"],
    "script-src": [
      "'self'",
      "'unsafe-inline'",
      dev && "'unsafe-eval'", // React's development build
      clerk,
      "https://challenges.cloudflare.com",
      clerkProtect,
      "https://connect.facebook.net",
      UMAMI_SCRIPT_ORIGIN, // landing-page analytics (C-194)
      POSTHOG_ASSETS_HOST, // the dashboard's PostHog loads its replay and error parts (C-225)
    ],
    "style-src": ["'self'", "'unsafe-inline'"],
    "img-src": ["'self'", "blob:", "data:", "https:"], // any HTTPS picture: products imported from shops and other sites (C-215)
    "media-src": ["'self'", "blob:", "https://res.cloudinary.com", ...platformMedia],
    "font-src": ["'self'"],
    "connect-src": [
      "'self'",
      api,
      clerk,
      clerkProtect,
      "https://api.cloudinary.com",
      "https://www.googleapis.com", // the browser uploads a video straight to YouTube
      "https://res.cloudinary.com",
      sentry,
      "https://*.facebook.com",
      UMAMI_COLLECTOR,
      POSTHOG_INGEST_HOST, // the dashboard's PostHog events (C-225)
      POSTHOG_ASSETS_HOST, // its remote config, which switches replay and error capture on
    ],
    "frame-src": ["'self'", "https://challenges.cloudflare.com", clerkProtect, "https://*.facebook.com"],
    "worker-src": ["'self'", "blob:"],
    "manifest-src": ["'self'"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
  };
  const parts = Object.entries(directives).map(([name, values]) =>
    [name, ...new Set(values.filter((value): value is string => Boolean(value)))].join(" "),
  );
  if (!dev && servedOverHttps(env)) parts.push("upgrade-insecure-requests");
  return parts.join("; ");
}

const PERMISSIONS_POLICY = [
  "accelerometer",
  "bluetooth",
  "browsing-topics",
  "camera",
  "display-capture",
  "geolocation",
  "gyroscope",
  "hid",
  "magnetometer",
  "microphone",
  "midi",
  "payment",
  "serial",
  "usb",
  "xr-spatial-tracking",
]
  .map((feature) => `${feature}=()`)
  .join(", ");

export function securityHeaders(env: Env): { key: string; value: string }[] {
  return [
    { key: "Content-Security-Policy", value: contentSecurityPolicy(env) },
    // Two years, every subdomain, and eligible for the browsers' preload list (hstspreload.org asks
    // for at least a year, includeSubDomains and preload). Submitting the domain is the owner's step.
    { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    {
      key: "Permissions-Policy",
      // Features the app never uses are off for every origin, embedded frames included.
      value: PERMISSIONS_POLICY,
    },
    // Meta's Embedded Signup popup reports back to this window, so popups keep their opener.
    { key: "Cross-Origin-Opener-Policy", value: "same-origin-allow-popups" },
    // Flash and PDF readers may not load cross-domain policy files from this origin.
    { key: "X-Permitted-Cross-Domain-Policies", value: "none" },
  ];
}
