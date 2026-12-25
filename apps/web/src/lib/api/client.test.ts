import { beforeEach, describe, expect, it, vi } from "vitest";

const captureApiFailure = vi.fn();
vi.mock("@/lib/posthog", () => ({ captureApiFailure: (...args: unknown[]) => captureApiFailure(...args) }));

import { makeApi } from "./client";

const BASE = "https://api.test";

function apiAnswering(fetch: (request: Request) => Promise<Response>) {
  return makeApi(async () => "token", { baseUrl: BASE, fetch });
}

function problem(status: number, code: string) {
  return new Response(JSON.stringify({ type: "about:blank", title: "x", status, code, request_id: "body-id" }), {
    status,
    headers: { "Content-Type": "application/problem+json", "X-Request-ID": "req_9" },
  });
}

beforeEach(() => captureApiFailure.mockClear());

describe("makeApi failure reports", () => {
  it("reports a failed call with its code and request id, not its body", async () => {
    const api = apiAnswering(async () => problem(409, "conflict"));
    const { error } = await api.GET("/v1/workspaces");
    expect(error).toMatchObject({ code: "conflict" }); // the caller still reads the body
    expect(captureApiFailure).toHaveBeenCalledWith({
      method: "GET",
      url: `${BASE}/v1/workspaces`,
      status: 409,
      code: "conflict",
      requestId: "req_9",
    });
  });

  it("skips successes and 401s", async () => {
    await apiAnswering(async () => Response.json([])).GET("/v1/workspaces");
    await apiAnswering(async () => problem(401, "unauthenticated")).GET("/v1/workspaces");
    expect(captureApiFailure).not.toHaveBeenCalled();
  });

  it("reports a network error and a timeout, not a cancelled request", async () => {
    const failWith = (error: unknown) => apiAnswering(async () => Promise.reject(error)).GET("/v1/workspaces").catch(() => {});
    await failWith(new TypeError("Failed to fetch"));
    await failWith(new DOMException("timed out", "TimeoutError"));
    await failWith(new DOMException("aborted", "AbortError"));
    expect(captureApiFailure.mock.calls.map(([failure]) => failure.code)).toEqual(["network", "timeout"]);
    expect(captureApiFailure).toHaveBeenCalledWith(expect.objectContaining({ network: true, method: "GET" }));
  });
});
