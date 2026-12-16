"use client";

import { useAuth } from "@clerk/nextjs";
import { useEffect } from "react";

import { identifyUser, setWorkspaceGroup, startPostHog } from "@/lib/posthog";

/**
 * Starts PostHog for the signed-in user (lib/posthog.ts). The signed-in layout renders it only once
 * Clerk has a session; without NEXT_PUBLIC_POSTHOG_KEY it does nothing.
 */
export function PostHogAnalytics() {
  const { userId } = useAuth();
  useEffect(() => {
    if (!userId) return;
    void startPostHog(userId);
    identifyUser(userId);
  }, [userId]);
  return null;
}

/** The open workspace as PostHog's "workspace" group; the workspace layout renders it. */
export function PostHogWorkspace({ id, plan }: { id: string; plan: string }) {
  useEffect(() => setWorkspaceGroup(id, plan), [id, plan]);
  return null;
}
