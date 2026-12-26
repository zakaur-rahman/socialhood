"use client";

import {
  BookOpen,
  CalendarClock,
  Clock,
  CreditCard,
  ExternalLink,
  Gauge,
  Layers,
  Sparkles,
  Zap,
} from "lucide-react";
import type { Route } from "next";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { PLATFORM_LOGO_BG, PlatformGlyph } from "@/components/connections/PlatformGlyph";
import { SettingsCard } from "@/components/settings/SettingsCard";
import { SettingsFrame, SettingsPageHeader } from "@/components/settings/SettingsPageHeader";
import { ErrorState } from "@/components/states/ErrorState";
import { PageSkeleton } from "@/components/states/PageSkeleton";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardInset } from "@/components/ui/card";
import { Meter, meterLevel, type MeterKind } from "@/components/ui/meter";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useBilling, useBillingPlans, useCancelPlan, useResumePlan } from "@/lib/api/queries";
import type { BillingState } from "@/lib/api/types";
import {
  TRIAL_DAYS,
  billingDate,
  billingOpen,
  canCheckout,
  canStartCheckout,
  meterViews,
  planStatus,
  type MeterView,
} from "@/lib/billing/plan";
import {
  PLAN_NAME,
  PRICE_TAX_NOTE,
  billingCopy,
  formatPrice,
  limitText,
  planIncludes,
  pricePerPeriod,
  renewalLine,
} from "@/lib/copy";
import { toastError } from "@/lib/toast-error";
import { cn } from "@/lib/utils";
import { useCurrentWorkspace } from "@/lib/workspace";
import { EYEBROW, PAGE_TITLE, SECTION_TITLE } from "@/styles/tokens";

import {
  CONFIRM_POLL_MS,
  CONFIRM_TIMEOUT_MS,
  CheckoutReturn,
  isConfirmed,
  useCheckoutConfirmation,
} from "./CheckoutReturn";
import { PaymentHistory } from "./PaymentHistory";
import { ChangePlanDialog, type PlanSwitch } from "./ChangePlanDialog";
import { PlanCards } from "./PlanCards";
import { useOpenPortal, useStartCheckout } from "./use-billing-actions";

/** The entitlement key each usage metric is limited by, for "Free includes …" at 100 %. */
const ENTITLEMENT_FOR_METRIC: Record<string, string> = {
  ai_credits: "ai_credits_monthly",
  scheduled_posts: "scheduled_posts_monthly",
  channels: "channels_total",
  instagram_accounts: "instagram_accounts",
  whatsapp_accounts: "accounts_per_platform",
  facebook_accounts: "accounts_per_platform",
  youtube_accounts: "youtube_accounts",
  telegram_accounts: "accounts_per_platform",
};

const METER_ICON: Record<string, ReactNode> = {
  ai_credits: <Sparkles />,
  scheduled_posts: <CalendarClock />,
  knowledge_characters: <BookOpen />,
  active_automations: <Zap />,
  pending_scheduled_messages: <Clock />,
  instagram_accounts: <PlatformGlyph platform="instagram" />,
  whatsapp_accounts: <PlatformGlyph platform="whatsapp" />,
  facebook_accounts: <PlatformGlyph platform="facebook" />,
  youtube_accounts: <PlatformGlyph platform="youtube" />,
  telegram_accounts: <PlatformGlyph platform="telegram" />,
};

const METER_ICON_BG: Record<string, string> = {
  instagram_accounts: `${PLATFORM_LOGO_BG.instagram} text-on-brand`,
  whatsapp_accounts: `${PLATFORM_LOGO_BG.whatsapp} text-on-brand`,
  facebook_accounts: `${PLATFORM_LOGO_BG.facebook} text-on-brand`,
  youtube_accounts: `${PLATFORM_LOGO_BG.youtube} text-on-brand`,
  telegram_accounts: `${PLATFORM_LOGO_BG.telegram} text-on-brand`,
};

/** Places, not allowances (VH-007): filling them is normal use, so the meter never warns. */
const SLOT_METRICS = new Set(["instagram_accounts", "whatsapp_accounts", "facebook_accounts", "youtube_accounts", "telegram_accounts", "active_automations"]);

/** FR-BIL-07, said before the owner cancels: what moving to Free changes. Nothing is deleted. */
const DOWNGRADE_EFFECTS =
  "Accounts in Auto switch to Suggest, AI-reply automations pause, automations over Free's limit pause, and WhatsApp and any channels beyond Free's 2 become read-only. Nothing is deleted.";

type BillingTab = "usage" | "billing";

/**
 * UX-SCR-07 Billing, F-15, FR-BIL-02…06: the current plan and its status, usage meters for every
 * limited entitlement, the plans, and the owner's actions (checkout, Manage billing in Dodo's
 * portal, cancel and resume, each confirmed). After checkout Dodo returns here with
 * ?checkout=return; the page waits for the webhook and never assumes the payment worked.
 * Owners manage; admins see it read-only; agents are sent to their own notification settings.
 * C-066: a plan hero, a grid of quota meters, the plans side by side and the payment history.
 * C-171: the plan stays on top; Usage (the default) and Billing are tabs. ?tab=billing opens Billing,
 * so a "See plans" link lands on the plans and a reload keeps the tab.
 */
export function BillingPage() {
  const workspace = useCurrentWorkspace();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const agent = workspace.role === "agent";
  const [returned] = useState(() => params.get("checkout") === "return");
  const [tab, setTab] = useState<BillingTab>(() => (params.get("tab") === "billing" ? "billing" : "usage"));
  const returnedAt = useRef<number | null>(null);
  useEffect(() => {
    if (returned) returnedAt.current ??= Date.now();
  }, [returned]);
  const billing = useBilling(workspace.id, !agent, {
    // F-15: poll every 3 s for up to 60 s while waiting for the webhook (usage.updated refetches
    // sooner when it arrives).
    refetchInterval: (query) =>
      returned &&
      !isConfirmed(query.state.data) &&
      (returnedAt.current === null || Date.now() - returnedAt.current < CONFIRM_TIMEOUT_MS)
        ? CONFIRM_POLL_MS
        : false,
  });
  const phase = useCheckoutConfirmation(returned, billing.data);
  const [noticeDone, setNoticeDone] = useState(false);
  const plans = useBillingPlans(!agent);
  const checkout = useStartCheckout(workspace.id);
  const [switching, setSwitching] = useState<PlanSwitch | null>(null);

  useEffect(() => {
    if (agent) router.replace(`/w/${workspace.slug}/settings/notifications` as Route);
  }, [agent, router, workspace.slug]);

  // Drop ?checkout=return from the address once read, so a reload doesn't wait again.
  useEffect(() => {
    if (returned && params.get("checkout")) router.replace(pathname as Route, { scroll: false });
  }, [returned, params, pathname, router]);

  if (agent || billing.isPending) return <PageSkeleton rows={3} />;
  if (billing.isError) return <ErrorState error={billing.error} onRetry={() => void billing.refetch()} />;

  const state = billing.data;
  const isOwner = workspace.role === "owner";
  const chooseTab = (next: string) => {
    const chosen: BillingTab = next === "billing" ? "billing" : "usage";
    setTab(chosen);
    router.replace(`${pathname}${chosen === "billing" ? "?tab=billing" : ""}` as Route, { scroll: false });
  };
  return (
    <SettingsFrame
      header={
        <SettingsPageHeader
          title="Billing and usage"
          description="Your plan, what this workspace has used of it, and every payment."
        />
      }
    >
      <div className="space-y-6">
        {phase && !noticeDone ? (
          <CheckoutReturn phase={phase} billing={state} onDone={() => setNoticeDone(true)} />
        ) : null}
        <CurrentPlan
          billing={state}
          isOwner={isOwner}
          checkout={checkout}
          trialDays={plans.data?.items.find((offer) => offer.plan === "pro")?.trial_days || TRIAL_DAYS}
          proPrice={plans.data?.items.find((offer) => offer.plan === "pro")?.price ?? null}
        />
        <Tabs value={tab} onValueChange={chooseTab} className="gap-6">
          <TabsList size="xl" className="w-full sm:w-72">
            <TabsTrigger value="usage">
              Usage
              {usageRanOut(state, workspace.timezone) ? (
                <>
                  <span aria-hidden className="ml-1.5 size-1.5 rounded-full bg-danger mark-forced" data-testid="usage-ran-out" />
                  <span className="sr-only"> (a limit has run out)</span>
                </>
              ) : null}
            </TabsTrigger>
            <TabsTrigger value="billing">Billing</TabsTrigger>
          </TabsList>
          <TabsContent value="usage">
            <Usage billing={state} />
          </TabsContent>
          <TabsContent value="billing" className="space-y-6">
            <section aria-labelledby="plans-title" className="space-y-4">
              <div className="space-y-1">
                <h2 id="plans-title" className={SECTION_TITLE}>
                  Compare plans
                </h2>
                <p className="text-sm text-fg-secondary">
                  What each plan includes. Contacts are unlimited on every plan. {PRICE_TAX_NOTE}{billingOpen(state) ? "" : " Paid plans are coming soon."}
                </p>
              </div>
              <PlanCards plans={plans} billing={state} isOwner={isOwner} checkout={checkout} onSwitch={setSwitching} />
              <ChangePlanDialog billing={state} target={switching} onClose={() => setSwitching(null)} />
            </section>
            <PaymentHistory />
          </TabsContent>
        </Tabs>
      </div>
    </SettingsFrame>
  );
}

function CurrentPlan({
  billing,
  isOwner,
  checkout,
  trialDays,
  proPrice,
}: {
  billing: BillingState;
  isOwner: boolean;
  checkout: ReturnType<typeof useStartCheckout>;
  trialDays: number;
  /** Creator's monthly price, for the renewal line under the button (P-3); null until it loads. */
  proPrice: { amount_minor: number; currency: string } | null;
}) {
  const workspace = useCurrentWorkspace();
  const portal = useOpenPortal(workspace.id);
  const cancel = useCancelPlan(workspace.id);
  const resume = useResumePlan(workspace.id);
  const [confirm, setConfirm] = useState<"cancel" | "resume" | null>(null);
  const status = planStatus(billing, workspace.timezone);
  const name = PLAN_NAME[billing.plan];
  const periodEnd = billing.status === "trialing" ? (billing.trial_ends_at ?? billing.current_period_end) : billing.current_period_end;
  const endsOn = periodEnd ? billingDate(periodEnd, workspace.timezone) : null;
  const price = billing.current_price;
  const mayCheckout = canStartCheckout(billing);
  // C-149: a Free workspace on a server without billing is told why there's no upgrade.
  const notOnSale = canCheckout(billing) && !billingOpen(billing);
  const trial = billing.status === "trialing";

  const runCancel = () =>
    cancel.mutate(undefined, {
      onSuccess: (next) => {
        const date = next.current_period_end ?? next.trial_ends_at;
        toast.success(date ? billingCopy.cancelled(name, billingDate(date, workspace.timezone)) : "Cancelled");
      },
      onError: (error) => toastError(error),
    });
  const runResume = () =>
    resume.mutate(undefined, {
      onSuccess: () => toast.success(billingCopy.resumed(name)),
      onError: (error) => toastError(error),
    });

  const actions = isOwner ? (
    <div className="flex flex-wrap gap-2 md:justify-end">
      {notOnSale ? <p className="text-sm text-fg-secondary">{billingCopy.paidPlansSoon}</p> : null}
      {mayCheckout ? (
        <div className="flex flex-col gap-1 md:items-end">
          <Button
            size="lg"
            loading={checkout.pending && checkout.plan === "pro"}
            disabled={checkout.pending && checkout.plan !== "pro"}
            onClick={() => checkout.start("pro")}
          >
            {billing.trial_eligible ? billingCopy.trialCta(trialDays) : billingCopy.upgradeCta}
          </Button>
          {proPrice ? (
            <p className="max-w-72 text-xs text-fg-secondary md:text-right" data-testid="renewal-line">
              {renewalLine(formatPrice(proPrice), "month", billing.trial_eligible ? trialDays : 0, new Date())}
            </p>
          ) : null}
        </div>
      ) : null}
      {billing.status !== "free" ? (
        <Button
          variant={billing.status === "on_hold" ? "default" : "secondary"}
          size="lg"
          loading={portal.pending}
          onClick={portal.open}
        >
          <ExternalLink aria-hidden /> {billing.status === "on_hold" ? "Update payment method" : "Manage billing"}
        </Button>
      ) : null}
      {status.resumable ? (
        <Button variant="secondary" size="lg" loading={resume.isPending} onClick={() => setConfirm("resume")}>
          Resume {name}
        </Button>
      ) : null}
      {status.cancellable ? (
        <Button variant="ghost" size="lg" loading={cancel.isPending} onClick={() => setConfirm("cancel")}>
          {trial ? "Cancel trial" : "Cancel plan"}
        </Button>
      ) : null}
    </div>
  ) : (
    <p className="text-sm text-fg-secondary">{billingCopy.ownerOnly}</p>
  );

  return (
    <Card asChild padding="roomy" className="space-y-4">
    <section aria-labelledby="plan-title">
      <div className="flex flex-col gap-5 md:flex-row md:items-center md:justify-between">
        <div className="flex min-w-0 items-start gap-4">
          <span aria-hidden className="grid size-12 shrink-0 place-items-center rounded-xl bg-raised text-fg-secondary">
            <CreditCard className="size-6" />
          </span>
          <div className="min-w-0 space-y-1">
            <p className={EYEBROW}>Current plan</p>
            <div className="flex flex-wrap items-center gap-2">
              <h2 id="plan-title" className={PAGE_TITLE}>
                {status.plan}
              </h2>
              {status.badge.label !== status.plan ? (
                <Badge tone={status.badge.tone} size="md">
                  {status.badge.label}
                </Badge>
              ) : null}
            </div>
            <p className={cn("text-sm", status.badge.tone === "danger" ? "text-danger-fg" : "text-fg-secondary")}>
              {status.line}
            </p>
          </div>
        </div>
        {actions}
      </div>
      {checkout.error ? (
        <Alert tone="danger">{checkout.error}</Alert>
      ) : null}

      <AlertDialog open={confirm !== null} onOpenChange={(open) => (open ? undefined : setConfirm(null))}>
        <AlertDialogContent>
          {confirm === "cancel" ? (
            <>
              <AlertDialogHeader>
                <AlertDialogTitle>{trial ? "Cancel the trial?" : `Cancel ${name}?`}</AlertDialogTitle>
                <AlertDialogDescription>
                  {trial
                    ? `${name} stays until the trial ends${endsOn ? ` on ${endsOn}` : ""}, and your card isn't charged. `
                    : `${name} stays until ${endsOn ?? "the end of this billing period"}. `}
                  Then the workspace moves to Free. {DOWNGRADE_EFFECTS}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Keep {name}</AlertDialogCancel>
                <AlertDialogAction variant="destructive" onClick={runCancel}>
                  {trial ? "Cancel trial" : "Cancel plan"}
                </AlertDialogAction>
              </AlertDialogFooter>
            </>
          ) : (
            <>
              <AlertDialogHeader>
                <AlertDialogTitle>Resume {name}?</AlertDialogTitle>
                <AlertDialogDescription>
                  {`${name} renews${endsOn ? ` on ${endsOn}` : ""}${price ? ` at ${pricePerPeriod(price)}` : ""}, and the workspace keeps its limits.`}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Not now</AlertDialogCancel>
                <AlertDialogAction onClick={runResume}>
                  Resume {name}
                </AlertDialogAction>
              </AlertDialogFooter>
            </>
          )}
        </AlertDialogContent>
      </AlertDialog>
    </section>
    </Card>
  );
}

/**
 * FR-BIL-05 "Resource quotas & usage" (C-066): a meter for every limit GET …/billing counts, with
 * its percentage and, for a monthly allowance, when it resets; warning at 80 % and danger at
 * 100 %. The plan's other limits are listed (the UI never counts usage itself, TR-BIL-04).
 */
/** Whether a monthly allowance is used up (credits, posts). A full slot, like the one Instagram account Free allows, isn't running out. */
function usageRanOut(billing: BillingState, timeZone: string): boolean {
  return meterViews(billing.usage, timeZone).some(
    (meter) => !SLOT_METRICS.has(meter.metric) && meterLevel(meter.used, meter.limit, "consumable") === "full",
  );
}

function Usage({ billing }: { billing: BillingState }) {
  const workspace = useCurrentWorkspace();
  const meters = meterViews(billing.usage, workspace.timezone);
  const metered = new Set(meters.map((meter) => ENTITLEMENT_FOR_METRIC[meter.metric] ?? meter.metric));
  const others = billing.entitlements.flatMap((item) =>
    typeof item.value === "number" && item.value > 0 && !metered.has(item.key) ? [limitText(item.key, item.value)] : [],
  ).filter((line): line is string => Boolean(line));
  if (meters.length === 0 && others.length === 0) return null;
  return (
    <SettingsCard
      id="usage"
      icon={<Gauge />}
      title="Resource quotas and usage"
      description={`What this workspace has used of ${PLAN_NAME[billing.plan]}'s limits.`}
    >
      {meters.length > 0 ? (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,15rem),1fr))] gap-3" aria-label="Usage">
          {meters.map((meter) => {
            const key = ENTITLEMENT_FOR_METRIC[meter.metric] ?? meter.metric;
            return (
              <QuotaTile
                key={meter.metric}
                meter={meter}
                // Only something that runs out says what the plan includes; a full slot (accounts, automations) is normal use.
                fullMessage={
                  meter.limit && !SLOT_METRICS.has(meter.metric) ? (planIncludes(key, meter.limit, billing.plan) ?? undefined) : undefined
                }
              />
            );
          })}
        </ul>
      ) : null}
      {others.length > 0 ? (
        <div className="mt-5 space-y-1.5 border-t border-line-subtle pt-4">
          <p className="flex items-center gap-2 text-xs font-medium text-fg-secondary">
            <Layers className="size-3.5" aria-hidden />
            {PLAN_NAME[billing.plan]} also includes
          </p>
          <ul className="grid gap-x-8 gap-y-1 text-sm sm:grid-cols-2" aria-label="Other limits">
            {others.map((line) => (
              <li key={line}>{line.charAt(0).toUpperCase() + line.slice(1)}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </SettingsCard>
  );
}

/** The share used, rounded down so it reads 100% only when full (the ring's rule); "<1%" for a little. */
function percentText(used: number, limit: number): string {
  const share = (used / limit) * 100;
  if (used > 0 && share < 1) return "<1%";
  return `${Math.min(999, Math.floor(share))}%`;
}

/**
 * One quota (VH-007): its icon beside a Meter, which draws the label, "{used} of {limit} {unit}",
 * the bar and, at 100%, the full message. Accounts and automations are slots: full is normal use,
 * so they say a neutral "All used" and never turn red. The reset date sits underneath.
 */
function QuotaTile({ meter, fullMessage }: { meter: MeterView; fullMessage?: string }) {
  const kind: MeterKind = SLOT_METRICS.has(meter.metric) ? "slot" : "consumable";
  const level = meterLevel(meter.used, meter.limit, kind);
  const tone = level === "full" && kind === "consumable" ? "danger" : level === "warning" ? "warning" : "neutral";
  return (
    <CardInset asChild className="flex flex-col gap-3">
      <li>
        <div className="flex items-start gap-3">
          <span
            aria-hidden
            className={cn(
              "grid size-8 shrink-0 place-items-center rounded-lg text-fg-secondary [&_svg]:size-4",
              METER_ICON_BG[meter.metric],
            )}
          >
            {METER_ICON[meter.metric] ?? <Gauge />}
          </span>
          <Meter
            className="flex-1"
            label={meter.label}
            kind={kind}
            value={meter.used}
            max={meter.limit}
            unit={meter.unit}
            fullMessage={fullMessage}
          />
          <Badge tone={tone} size="md" className="tabular-nums">
            {percentText(meter.used, meter.limit ?? 1)}
          </Badge>
        </div>
        {meter.note ? <p className="text-xs text-fg-secondary">{meter.note}</p> : null}
      </li>
    </CardInset>
  );
}
