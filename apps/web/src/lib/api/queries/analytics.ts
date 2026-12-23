"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { useApi } from "../provider";
import type { AgeName, PostComparison, PostInsights, PostPerformance } from "../types";
import { keys } from "./keys";
import { unwrap } from "./unwrap";

/**
 * FR-ANL-02: one post's figures at an age. Without an age, the latest window the post has
 * reached; the answer says which age it used. "now" reads the platform (C-233), so it is read again
 * each time the post is opened.
 */
export function usePostPerformance(wid: string, postId: string, age: AgeName | "now" | null) {
  const api = useApi();
  return useQuery<PostPerformance>({
    queryKey: keys.postPerformance(wid, postId, age),
    // Another age keeps the figures on screen until its own arrive.
    placeholderData: keepPreviousData,
    staleTime: age === "now" ? 0 : undefined,
    queryFn: () =>
      age === "now"
        ? unwrap(api.GET("/v1/w/{wid}/analytics/posts/{post_id}/live", { params: { path: { wid, post_id: postId } } }))
        : unwrap(
            api.GET("/v1/w/{wid}/analytics/posts/{post_id}/performance", {
              params: { path: { wid, post_id: postId }, query: { age: age ?? undefined } },
            }),
          ),
  });
}

/** C-234: the post's Insights tab. The API keeps the platform's part for an hour. */
export function usePostInsights(wid: string, postId: string) {
  const api = useApi();
  return useQuery<PostInsights>({
    queryKey: keys.postInsights(wid, postId),
    queryFn: () =>
      unwrap(api.GET("/v1/w/{wid}/analytics/posts/{post_id}/insights", { params: { path: { wid, post_id: postId } } })),
  });
}

/**
 * TR-AGT-05: the post against the account's previous posts of the same format at the same age
 * (the API's defaults: the previous 10). ``enough_history`` is false below 3 comparable posts.
 */
export function usePostComparison(wid: string, postId: string, age: AgeName | null) {
  const api = useApi();
  return useQuery<PostComparison>({
    queryKey: keys.postComparison(wid, postId, age),
    placeholderData: keepPreviousData,
    queryFn: () =>
      unwrap(
        api.GET("/v1/w/{wid}/analytics/posts/{post_id}/compare", {
          params: { path: { wid, post_id: postId }, query: { age: age ?? undefined } },
        }),
      ),
  });
}
