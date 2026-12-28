"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { applyComment, applyPost, removeComment, type CommentPages, type PostPages } from "@/lib/comments/cache";

import { toastError } from "@/lib/toast-error";

import type { Api } from "../client";
import { isNotFound } from "../errors";
import { useApi } from "../provider";
import type {
  CommentCounts,
  CommentFilter,
  CommentList,
  CommentSuggestion,
  PostComment,
  PostDetail,
  PostList,
  PostSort,
  PostText,
  PostTextUpdate,
} from "../types";
import { keys } from "./keys";
import { expectOk, unwrap } from "./unwrap";

export type { CommentPages, PostPages };

/** Both the picker and the grid read 24 posts a page (divisible by the grid's 2, 3 and 4 columns). */
const POSTS_PAGE = 24;

function postsQuery(api: Api, wid: string, accountId: string | null, q: string, sort: PostSort = "recent") {
  return {
    queryKey: keys.posts(wid, accountId, q.trim(), sort),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }: { pageParam: string | null }) =>
      unwrap(
        api.GET("/v1/w/{wid}/posts", {
          params: {
            path: { wid },
            query: {
              account_id: accountId ?? undefined,
              q: q.trim() || undefined,
              cursor: pageParam ?? undefined,
              limit: POSTS_PAGE,
              sort,
            },
          },
        }),
      ),
    getNextPageParam: (last: PostList) => last.next_cursor ?? null,
  };
}

// ---- reading

/** The Comments nav badge: comments waiting for a reply; kept fresh by comment.* events. */
export function useCommentCounts(wid: string) {
  const api = useApi();
  return useQuery<CommentCounts>({
    queryKey: keys.commentCounts(wid),
    queryFn: () => unwrap(api.GET("/v1/w/{wid}/comments/counts", { params: { path: { wid } } })),
  });
}

/** The automation post picker (UX-SCR-03): one account's synced posts, newest first, searchable. */
export function usePosts(wid: string, accountId: string | null, q: string, enabled = true) {
  const api = useApi();
  return useInfiniteQuery<PostList, Error, PostPages, ReturnType<typeof keys.posts>, string | null>({
    ...postsQuery(api, wid, accountId, q),
    enabled: enabled && Boolean(accountId),
  });
}

/**
 * The Comments grid (FR-CMT-03): every account's posts, or one account's, newest first, or with the
 * most comments waiting for a reply first (D-11).
 */
export function usePostGrid(wid: string, accountId: string | null, sort: PostSort = "recent") {
  const api = useApi();
  return useInfiniteQuery<PostList, Error, PostPages, ReturnType<typeof keys.posts>, string | null>({
    ...postsQuery(api, wid, accountId, "", sort),
    // Switching accounts keeps the cards on screen until the other account's arrive.
    placeholderData: (previous) => previous,
  });
}

/** FR-CMT-04: the post with its counts, sentiment split, summary and topics. post.updated patches it. */
export function usePost(wid: string, postId: string) {
  const api = useApi();
  return useQuery<PostDetail>({
    queryKey: keys.post(wid, postId),
    queryFn: () => unwrap(api.GET("/v1/w/{wid}/posts/{post_id}", { params: { path: { wid, post_id: postId } } })),
  });
}

/** UX-SCR-05: the post's comments, newest first, narrowed by one filter chip. */
export function usePostComments(wid: string, postId: string, filter: CommentFilter) {
  const api = useApi();
  return useInfiniteQuery<CommentList, Error, CommentPages, ReturnType<typeof keys.postComments>, string | null>({
    queryKey: keys.postComments(wid, postId, filter),
    initialPageParam: null,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/v1/w/{wid}/posts/{post_id}/comments", {
          params: {
            path: { wid, post_id: postId },
            query: { filter, cursor: pageParam ?? undefined, limit: 30 },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
}

/**
 * C-245: reads the post's comments from its platform each time the post is opened or the page is
 * refreshed, then reloads the list and the counts. The saved comments show meanwhile.
 */
export function useFetchPostComments(wid: string, postId: string) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useQuery<boolean>({
    queryKey: keys.postFetch(wid, postId),
    queryFn: async () => {
      await expectOk(
        api.POST("/v1/w/{wid}/posts/{post_id}/comments/fetch", { params: { path: { wid, post_id: postId } } }),
      ).catch((error: unknown) => {
        // C-246: the video was deleted on YouTube, so the lists leave it out now.
        if (isNotFound(error)) void queryClient.invalidateQueries({ queryKey: keys.postLists(wid) });
        throw error;
      });
      void queryClient.invalidateQueries({ queryKey: keys.postCommentLists(wid, postId) });
      void queryClient.invalidateQueries({ queryKey: keys.post(wid, postId) });
      return true;
    },
    gcTime: 0,
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
}

// ---- changing

/** The summary card's Refresh (202): post.updated brings the new summary and topics. */
export function useRefreshPostSummary(wid: string, postId: string) {
  const api = useApi();
  return useMutation<void, Error, void>({
    mutationFn: () =>
      expectOk(api.POST("/v1/w/{wid}/posts/{post_id}/summary", { params: { path: { wid, post_id: postId } } })),
  });
}

/** C-243: the published post's text as the platform has it now, read each time the editor opens. */
export function usePostText(wid: string, postId: string) {
  const api = useApi();
  return useQuery<PostText>({
    queryKey: keys.postText(wid, postId),
    queryFn: () => unwrap(api.GET("/v1/w/{wid}/posts/{post_id}/text", { params: { path: { wid, post_id: postId } } })),
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
}

/** C-243: change the published post's text on its platform. */
export function useEditPost(wid: string, postId: string) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation<PostDetail, Error, PostTextUpdate>({
    mutationFn: (body) =>
      unwrap(api.PUT("/v1/w/{wid}/posts/{post_id}/text", { params: { path: { wid, post_id: postId } }, body })),
    onSuccess: (post) => applyPost(queryClient, wid, post),
  });
}

export type CommentReply = { comment: PostComment; text: string; idempotencyKey: string };

/** A public reply under the comment (200 once Instagram accepts it). */
export function useReplyToComment(wid: string) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation<PostComment, Error, CommentReply>({
    mutationFn: ({ comment, text, idempotencyKey }) =>
      unwrap(
        api.POST("/v1/w/{wid}/comments/{comment_id}/reply", {
          params: { path: { wid, comment_id: comment.id }, header: { "Idempotency-Key": idempotencyKey } },
          body: { text },
        }),
      ),
    onSuccess: (comment) => applyComment(queryClient, wid, comment),
  });
}

/** C-241: a reply drafted by the AI for the member to edit and send (2 credits). Nothing is sent. */
export function useSuggestCommentReply(wid: string, commentId: string) {
  const api = useApi();
  return useMutation<CommentSuggestion, Error, "reply" | "dm">({
    mutationFn: (kind) =>
      unwrap(
        api.POST("/v1/w/{wid}/comments/{comment_id}/suggest-reply", {
          params: { path: { wid, comment_id: commentId } },
          body: { kind },
        }),
      ),
    onError: (error) => toastError(error),
  });
}

/**
 * The one private reply Instagram allows per comment (202: the DM is queued in the commenter's
 * conversation). A second one is 409 conflict.
 */
export function usePrivateReply(wid: string) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation<PostComment, Error, CommentReply>({
    mutationFn: ({ comment, text, idempotencyKey }) =>
      unwrap(
        api.POST("/v1/w/{wid}/comments/{comment_id}/private-reply", {
          params: { path: { wid, comment_id: comment.id }, header: { "Idempotency-Key": idempotencyKey } },
          body: { text },
        }),
      ),
    onSuccess: (comment) => applyComment(queryClient, wid, comment),
  });
}

/** Hide or show again on Instagram; the answer is the comment as it now is. */
export function useSetCommentHidden(wid: string) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation<PostComment, Error, { comment: PostComment; hidden: boolean }>({
    mutationFn: ({ comment, hidden }) =>
      unwrap(
        hidden
          ? api.POST("/v1/w/{wid}/comments/{comment_id}/hide", { params: { path: { wid, comment_id: comment.id } } })
          : api.POST("/v1/w/{wid}/comments/{comment_id}/unhide", { params: { path: { wid, comment_id: comment.id } } }),
      ),
    onSuccess: (comment) => applyComment(queryClient, wid, comment),
  });
}

/** Admins: delete on Instagram (204). The row leaves every list; post.updated brings the counts. */
export function useDeleteComment(wid: string) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation<void, Error, PostComment>({
    mutationFn: (comment) =>
      expectOk(api.DELETE("/v1/w/{wid}/comments/{comment_id}", { params: { path: { wid, comment_id: comment.id } } })),
    onSuccess: (_, comment) => removeComment(queryClient, wid, comment.post_id, comment.id),
  });
}
