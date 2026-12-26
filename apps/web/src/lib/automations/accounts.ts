import type { SocialAccount } from "@/lib/api/types";

/** Platforms whose accounts automations work on. */
export const AUTOMATION_PLATFORMS = ["instagram", "facebook", "telegram"] as const;

/**
 * Automations run on Instagram accounts, Facebook Pages and Telegram accounts that are still
 * connected (FR-AUT-01, GR-29, C-239).
 */
export function automationAccounts(accounts: SocialAccount[]): SocialAccount[] {
  return accounts.filter(
    (account) => (AUTOMATION_PLATFORMS as readonly string[]).includes(account.platform) && account.status !== "disconnected",
  );
}

/** Entry links and conversation starters are Instagram's and Messenger's. */
export function metaAccounts(accounts: SocialAccount[]): SocialAccount[] {
  return automationAccounts(accounts).filter((account) => account.platform !== "telegram");
}

/** Platforms the Comments page lists: automations stay on Instagram and Facebook. */
export const COMMENT_PLATFORMS = ["instagram", "facebook", "youtube"] as const;

export function commentAccounts(accounts: SocialAccount[]): SocialAccount[] {
  return accounts.filter(
    (account) => (COMMENT_PLATFORMS as readonly string[]).includes(account.platform) && account.status !== "disconnected",
  );
}

/**
 * Instagram accounts that are still connected: what only Instagram has (story mentions) and
 * publishing, until Pages publish too (GR-30).
 */
export function instagramAccounts(accounts: SocialAccount[]): SocialAccount[] {
  return accounts.filter((account) => account.platform === "instagram" && account.status !== "disconnected");
}

/** "@handle", else the name, else what kind of account it is. */
export function accountLabel(
  account: Pick<SocialAccount, "username" | "display_name"> & { platform?: string },
): string {
  if (account.username) return `@${account.username}`;
  return account.display_name ?? (account.platform === "facebook" ? "Facebook Page" : account.platform === "youtube" ? "YouTube channel" : account.platform === "telegram" ? "Telegram account" : "Instagram account");
}
