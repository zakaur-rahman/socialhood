import type { CaptureResult } from "posthog-js";
import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFailureProperties, pathTemplate, posthogOptions, stripQuery } from "./posthog";

describe("pathTemplate", () => {
  it("replaces ids and drops the query", () => {
    expect(pathTemplate("https://api.amplychat.com/v1/workspaces/3f2b8c1e-9a4d-4e2f-8b1a-0c9d8e7f6a5b/contacts?q=priya")).toBe(
      "/v1/workspaces/:id/contacts",
    );
    expect(pathTemplate("/v1/conversations/01HZY3K8Q4M7N2P5R6S8T9V0WX/messages")).toBe("/v1/conversations/:id/messages");
    expect(pathTemplate("/v1/posts/17895695668004550/comments/42")).toBe("/v1/posts/:id/comments/:id");
    expect(pathTemplate("/v1/contacts/by-phone/%2B919876543210")).toBe("/v1/contacts/by-phone/:id");
    expect(pathTemplate("/v1/invites/someone@example.com")).toBe("/v1/invites/:id");
  });

  it("keeps words, versions and short names", () => {
    expect(pathTemplate("https://api.amplychat.com/v1/workspaces")).toBe("/v1/workspaces");
    expect(pathTemplate("/v1/auth/oauth2/callback/")).toBe("/v1/auth/oauth2/callback/");
  });
});

describe("apiFailureProperties", () => {
  it("sends the call's shape and outcome only", () => {
    expect(
      apiFailureProperties({
        method: "POST",
        url: "https://api.amplychat.com/v1/workspaces/3f2b8c1e-9a4d-4e2f-8b1a-0c9d8e7f6a5b/posts?draft=1",
        status: 422,
        code: "validation_error",
        requestId: "req_1",
      }),
    ).toEqual({ method: "POST", path: "/v1/workspaces/:id/posts", status: 422, code: "validation_error", request_id: "req_1", network_error: false });
  });

  it("marks a network failure", () => {
    expect(apiFailureProperties({ method: "GET", url: "/v1/me", network: true })).toMatchObject({
      status: null,
      code: "network",
      network_error: true,
    });
  });
});

describe("posthogOptions", () => {
  afterEach(() => window.history.replaceState(null, "", "/"));

  const options = posthogOptions("user_123");

  it("keeps nothing in the browser and masks all text", () => {
    expect(options).toMatchObject({
      api_host: "https://eu.i.posthog.com",
      ui_host: "https://eu.posthog.com",
      persistence: "memory",
      bootstrap: { distinctID: "user_123", isIdentifiedID: true },
      capture_pageview: "history_change",
      mask_all_text: true,
      mask_all_element_attributes: true,
      capture_exceptions: true,
      session_recording: { maskAllInputs: true, maskTextSelector: "*" },
    });
    const mask = options.session_recording?.maskAttributeFn;
    expect(mask?.("alt", "Priya Sharma")).toBe("*");
    expect(mask?.("href", "https://res.cloudinary.com/x/customer-photo.jpg")).toBe("*"); // an attachment link
    expect(options.capture_heatmaps).toBe(false);
    expect(mask?.("class", "flex")).toBe("flex");
  });

  it("strips queries from URLs and drops events off the dashboard", () => {
    const beforeSend = options.before_send as (event: CaptureResult | null) => CaptureResult | null;
    const event = () =>
      ({
        uuid: "1",
        event: "$pageview",
        properties: { $current_url: "https://dashboard.amplychat.com/w/acme/inbox?q=refund#x", $pathname: "/w/acme/inbox" },
        $set: { $current_url: "https://dashboard.amplychat.com/w/acme/inbox?q=refund" },
      }) as CaptureResult;

    window.history.replaceState(null, "", "/w/acme/inbox?q=refund");
    const sent = beforeSend(event());
    expect(sent?.properties.$current_url).toBe("https://dashboard.amplychat.com/w/acme/inbox");
    expect(sent?.$set?.$current_url).toBe("https://dashboard.amplychat.com/w/acme/inbox");

    window.history.replaceState(null, "", "/pricing");
    expect(beforeSend(event())).toBeNull();
  });

  it("drops the tab title, strips every URL property and scrubs error messages", () => {
    const beforeSend = options.before_send as (event: CaptureResult | null) => CaptureResult | null;
    window.history.replaceState(null, "", "/w/acme/inbox");
    const sent = beforeSend({
      uuid: "2",
      event: "$exception",
      properties: {
        title: "Priya Shah · Amplychat", // the open thread's contact
        $session_entry_url: "https://dashboard.amplychat.com/w/acme/contacts?q=98765",
        $session_entry_referrer: "https://dashboard.amplychat.com/w/acme/inbox?q=priya",
        $exception_list: [{ type: "ApiError", value: "No contact priya@example.com" }],
        $session_id: "s1",
        token: "phc_project",
      },
    } as unknown as CaptureResult);
    expect(sent?.properties.title).toBeUndefined();
    expect(sent?.properties.$session_entry_url).toBe("https://dashboard.amplychat.com/w/acme/contacts");
    expect(sent?.properties.$session_entry_referrer).toBe("https://dashboard.amplychat.com/w/acme/inbox");
    expect(sent?.properties.$exception_list).toEqual([{ type: "ApiError", value: "No contact [email]" }]);
    // PostHog's own fields stay as they are.
    expect(sent?.properties.$session_id).toBe("s1");
    expect(sent?.properties.token).toBe("phc_project");
  });

  it("strips the query from recorded network requests", () => {
    const mask = options.session_recording?.maskCapturedNetworkRequestFn;
    expect(mask?.({ name: "https://api.amplychat.com/v1/contacts?q=priya" } as never)?.name).toBe("https://api.amplychat.com/v1/contacts");
  });
});

describe("stripQuery", () => {
  it("drops the query and fragment", () => {
    expect(stripQuery("/w/acme/contacts?q=a#b")).toBe("/w/acme/contacts");
  });
});

describe("without NEXT_PUBLIC_POSTHOG_KEY", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("never loads PostHog", async () => {
    vi.stubEnv("NEXT_PUBLIC_POSTHOG_KEY", "");
    vi.resetModules();
    const { startPostHog } = await import("./posthog");
    expect(await startPostHog("user_123")).toBeNull();
  });
});

describe("switching user in one tab", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.doUnmock("posthog-js");
  });

  it("starts a fresh person and keeps the open workspace as the group", async () => {
    let distinctId = "user_a";
    const fake = {
      init: vi.fn(),
      get_distinct_id: () => distinctId,
      reset: vi.fn(),
      identify: vi.fn((id: string) => (distinctId = id)),
      group: vi.fn(),
    };
    vi.stubEnv("NEXT_PUBLIC_POSTHOG_KEY", "phc_test");
    vi.resetModules();
    vi.doMock("posthog-js", () => ({ default: fake }));
    const { identifyUser, setWorkspaceGroup, startPostHog } = await import("./posthog");

    await startPostHog("user_a");
    setWorkspaceGroup("ws_1", "pro");
    identifyUser("user_b");
    await startPostHog("user_b");

    expect(fake.reset).toHaveBeenCalledTimes(1);
    expect(fake.identify).toHaveBeenCalledWith("user_b");
    expect(fake.group).toHaveBeenLastCalledWith("workspace", "ws_1", { plan: "pro" });
    expect(fake.group).toHaveBeenCalledTimes(2);
  });
});
