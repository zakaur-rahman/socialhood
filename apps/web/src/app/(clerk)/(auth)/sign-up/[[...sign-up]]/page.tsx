import type { Metadata } from "next";

import { AuthShell } from "@/components/auth/AuthShell";
import { ThemedSignUp } from "@/components/auth/ThemedClerk";
import { cleanUtm, hasUtm } from "@/lib/marketing/utm";

export const metadata: Metadata = { title: "Create your account" };

type Query = Record<string, string | string[] | undefined>;

/**
 * FR-ACC-01 and F-01: sign-up lands on /app, which provisions the first workspace. C-228: campaign
 * tags on the link (utm_source, utm_medium, utm_campaign) are saved on the new user by Clerk.
 */
export default async function SignUpPage({ searchParams }: { searchParams: Promise<Query> }) {
  const utm = cleanUtm(await searchParams);
  return (
    <AuthShell mode="sign-up">
      <ThemedSignUp unsafeMetadata={hasUtm(utm) ? utm : undefined} />
    </AuthShell>
  );
}
