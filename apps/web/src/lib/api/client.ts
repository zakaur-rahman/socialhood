import createClient, { type Middleware } from "openapi-fetch";
import type { paths } from "@socialhood/api-client";

import { captureApiFailure } from "@/lib/posthog";

type ClientOptions = {
  /** Defaults to NEXT_PUBLIC_API_BASE_URL. */
  baseUrl?: string;
  /** Tests pass a fake fetch; the app uses the browser's. */
  fetch?: (request: Request) => Promise<Response>;
};

/**
 * The one API client (TR-FE-02). A provider creates it once with Clerk's getToken (P1); the
 * token is fetched per request because Clerk tokens live about 60 seconds (TR-AUTH-01).
 */
export function makeApi(getToken: () => Promise<string | null>, options: ClientOptions = {}) {
  const api = createClient<paths>({
    baseUrl: options.baseUrl ?? process.env.NEXT_PUBLIC_API_BASE_URL,
    ...(options.fetch ? { fetch: options.fetch } : {}),
  });
  const auth: Middleware = {
    async onRequest({ request }) {
      const token = await getToken();
      if (token) request.headers.set("Authorization", `Bearer ${token}`);
      return request;
    },
  };
  // Failed calls go to PostHog (only once the dashboard has started it): the shape, never a body.
  // A 401 is a signed-out tab, not a failure.
  const failures: Middleware = {
    async onResponse({ request, response }) {
      if (response.status < 400 || response.status === 401) return;
      const problem = (await response.clone().json().catch(() => null)) as { code?: unknown; request_id?: unknown } | null;
      captureApiFailure({
        method: request.method,
        url: request.url,
        status: response.status,
        code: typeof problem?.code === "string" ? problem.code : undefined,
        requestId: response.headers.get("x-request-id") ?? (typeof problem?.request_id === "string" ? problem.request_id : null),
      });
    },
    onError({ request, error }) {
      // A cancelled query (the page unmounted) is not a failure; a timeout is.
      if (error instanceof DOMException && error.name === "AbortError") return;
      const timeout = error instanceof DOMException && error.name === "TimeoutError";
      captureApiFailure({ method: request.method, url: request.url, code: timeout ? "timeout" : "network", network: true });
    },
  };
  api.use(auth, failures);
  return api;
}

export type Api = ReturnType<typeof makeApi>;
