/**
 * Product analytics and failure reports for the signed-in app: PostHog EU cloud. The public site
 * never loads it, and without NEXT_PUBLIC_POSTHOG_KEY nothing is downloaded or sent (local dev, CI,
 * e2e).
 *
 * Privacy (the site promises no tracking cookies and no banner; customers' messages are third-party
 * data):
 * - memory persistence only: no cookie, localStorage or sessionStorage; the Clerk user id is passed
 *   on every load (bootstrap) and is the only thing that identifies a person;
 * - replay masks every input and every text node, blocks pictures and video, and hides attributes
 *   that carry text; autocapture sends no element text or attributes;
 * - URLs lose their query and fragment (inbox and contact searches live there).
 *
 * Events go straight to PostHog EU (the CSP in lib/security/headers.ts allows its two hosts); a
 * first-party proxy would put every replay through our one server.
 */
import type { PostHog, PostHogConfig } from "posthog-js";

import { scrubValue } from "@/lib/sentry/scrub";

export const POSTHOG_INGEST_HOST = "https://eu.i.posthog.com";
/** Where the SDK loads its lazy parts (replay recorder, exception capture). */
export const POSTHOG_ASSETS_HOST = "https://eu-assets.i.posthog.com";
export const POSTHOG_UI_HOST = "https://eu.posthog.com";

/** The pages PostHog may report on: the signed-in app only. */
const DASHBOARD_PATH = /^\/(?:app|w|connect)(?:\/|$)/;

/** Attributes that can hold customer text or point at customer media (an avatar's alt is the
 * contact's name; an attachment's href opens the customer's picture). */
const TEXT_ATTRIBUTES = new Set([
  "alt",
  "title",
  "placeholder",
  "value",
  "aria-label",
  "aria-description",
  "aria-valuetext",
  "href",
  "src",
  "srcset",
  "poster",
]);

/** Event properties that hold a URL ($current_url, $session_entry_url, $referrer and the rest). */
const URL_PROPERTY = /(?:_url|referrer)$/;

/** Exception fields whose messages can carry the server's error text. */
const EXCEPTION_PROPERTIES = ["$exception_list", "$exception_values", "$exception_message", "$exception_steps"];

/** A URL without its query and fragment. */
export function stripQuery(url: string): string {
  return url.replace(/[?#].*$/, "");
}

export function posthogOptions(userId: string): Partial<PostHogConfig> {
  return {
    api_host: POSTHOG_INGEST_HOST,
    ui_host: POSTHOG_UI_HOST,
    persistence: "memory",
    // Memory persistence forgets the id on every load; the Clerk id keeps one person per user.
    bootstrap: { distinctID: userId, isIdentifiedID: true },
    person_profiles: "identified_only",
    capture_pageview: "history_change",
    capture_pageleave: true,
    autocapture: true,
    mask_all_text: true,
    mask_all_element_attributes: true,
    capture_exceptions: true,
    capture_heatmaps: false, // heatmaps key on the full URL, searches included
    disable_surveys: true,
    enable_recording_console_log: false,
    session_recording: {
      maskAllInputs: true,
      maskTextSelector: "*",
      blockSelector: "img, picture, video, canvas, svg image",
      maskAttributeFn: (name, value) => (TEXT_ATTRIBUTES.has(name) ? "*" : value),
      recordHeaders: false,
      recordBody: false,
      maskCapturedNetworkRequestFn: (request) => ({ ...request, name: stripQuery(request.name) }),
    },
    before_send: (event) => {
      if (!event) return null;
      // shortcut: in one-origin mode (dev) a client-side jump to the site keeps PostHog loaded; drop those events.
      if (!DASHBOARD_PATH.test(window.location.pathname)) return null;
      // The tab title can be a contact's name (the open thread).
      delete event.properties.title;
      for (const properties of [event.properties, event.$set, event.$set_once]) {
        for (const [key, value] of Object.entries(properties ?? {})) {
          if (properties && URL_PROPERTY.test(key) && typeof value === "string") properties[key] = stripQuery(value);
        }
      }
      // Emails and tokens out of error messages, as for Sentry.
      for (const key of EXCEPTION_PROPERTIES) {
        if (key in event.properties) event.properties[key] = scrubValue(event.properties[key]);
      }
      return event;
    },
  };
}

let loading: Promise<PostHog | null> | null = null;

/** Download and start PostHog once, as `userId`. Null without a key, or if the chunk fails to load. */
export function startPostHog(userId: string): Promise<PostHog | null> {
  const key = process.env.NEXT_PUBLIC_POSTHOG_KEY;
  if (!key) return Promise.resolve(null);
  if (!loading) {
    loading = import("posthog-js").then(
      ({ default: posthog }) => {
        posthog.init(key, posthogOptions(userId));
        return posthog;
      },
      () => null,
    );
  }
  return loading;
}

/** Run `fn` with PostHog if the app has started it; never starts it (the public site must not). */
function withPostHog(fn: (posthog: PostHog) => void): void {
  void loading?.then((posthog) => posthog && fn(posthog));
}

let workspace: { id: string; plan: string } | null = null;

/** The signed-in user, each visit; a different user in the same tab starts a fresh person. */
export function identifyUser(userId: string): void {
  withPostHog((posthog) => {
    if (posthog.get_distinct_id() === userId) return;
    posthog.reset(); // also forgets the group: set it again for the new person
    posthog.identify(userId);
    if (workspace) posthog.group("workspace", workspace.id, { plan: workspace.plan });
  });
}

/** The current workspace as a group, with its plan key and nothing else. */
export function setWorkspaceGroup(workspaceId: string, plan: string): void {
  workspace = { id: workspaceId, plan };
  withPostHog((posthog) => posthog.group("workspace", workspaceId, { plan }));
}

/** An error an error boundary caught. */
export function captureBoundaryError(error: unknown): void {
  withPostHog((posthog) => posthog.captureException(error));
}

/** UUIDs, ULIDs, numbers and other id-like segments (anything with a digit, 8+ long), or encoded values. */
const ID_SEGMENT = /^(?:\d+|(?=.*\d)[^/]{8,}|.*[%@+].*)$/;

/** A request path as a template: ids become `:id`, the query goes. "/v1/workspaces/:id/contacts" */
export function pathTemplate(url: string): string {
  let path: string;
  try {
    path = new URL(url, "http://x").pathname;
  } catch {
    path = stripQuery(url);
  }
  return path
    .split("/")
    .map((segment) => (segment && ID_SEGMENT.test(segment) ? ":id" : segment))
    .join("/");
}

export type ApiFailure = {
  method: string;
  url: string;
  status?: number;
  code?: string;
  requestId?: string | null;
  network?: boolean;
};

/** One `api_request_failed` event: the call's shape and outcome, never a body. */
export function apiFailureProperties(failure: ApiFailure) {
  return {
    method: failure.method,
    path: pathTemplate(failure.url),
    status: failure.status ?? null,
    code: failure.code ?? (failure.network ? "network" : null),
    request_id: failure.requestId ?? null,
    network_error: Boolean(failure.network),
  };
}

export function captureApiFailure(failure: ApiFailure): void {
  withPostHog((posthog) => posthog.capture("api_request_failed", apiFailureProperties(failure)));
}
