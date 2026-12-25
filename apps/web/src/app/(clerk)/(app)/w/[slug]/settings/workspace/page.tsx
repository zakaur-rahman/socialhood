"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Bot, Building2, CalendarCheck, Link2, ListChecks } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { SaveBar } from "@/components/settings/SaveBar";
import { SettingsCard } from "@/components/settings/SettingsCard";
import { SettingsFrame, SettingsPageHeader } from "@/components/settings/SettingsPageHeader";
import { ErrorState } from "@/components/states/ErrorState";
import { PageSkeleton } from "@/components/states/PageSkeleton";
import { CardInset } from "@/components/ui/card";
import { Field, FieldControl, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { DeleteWorkspace } from "@/components/workspace/DeleteWorkspace";
import { DEFAULT_AUTOMATION_DISCLOSURE as DEFAULT_DISCLOSURE } from "@/lib/ai/format";
import { ApiError } from "@/lib/api/errors";
import { useSocialAccounts, useUpdateWorkspace, useWorkspace } from "@/lib/api/queries";
import type { Workspace, WorkspacePatch } from "@/lib/api/types";
import { billingDate } from "@/lib/billing/plan";
import { PLAN_NAME, errorMessage } from "@/lib/copy";
import { useDocumentTitle } from "@/lib/document-title";
import { useCurrentWorkspace } from "@/lib/workspace";

const SLUG = /^[a-z0-9](?:[a-z0-9-]{1,46}[a-z0-9])$/;
/** WorkspacePatch.name (apps/api schemas/workspaces.py) and the workspaces.name check: 1–80. */
const NAME_MAX = 80;
/** WorkspacePatch.automation_disclosure: up to 60 characters. */
const DISCLOSURE_MAX = 60;

const schema = z.object({
  name: z.string().trim().min(1, "Enter a workspace name.").max(NAME_MAX, `Use ${NAME_MAX} characters or fewer.`),
  slug: z
    .string()
    .trim()
    .regex(SLUG, "Use 3 to 48 lowercase letters, numbers and hyphens, starting and ending with a letter or number."),
  timezone: z.string().min(1, "Choose a timezone from the list."),
  reply_language: z.string().min(1),
  disclosure_on: z.boolean(),
  automation_disclosure: z.string().trim().max(DISCLOSURE_MAX, `Use ${DISCLOSURE_MAX} characters or fewer.`),
  posts_need_approval: z.boolean(),
}).refine((values) => !values.disclosure_on || values.automation_disclosure.length > 0, {
  path: ["automation_disclosure"],
  message: "Enter the line to add, or turn the disclosure off.",
});
type Values = z.infer<typeof schema>;

const LANGUAGES = [
  ["auto", "Customer's language"],
  ["en", "English"],
  ["hi", "Hindi"],
  ["bn", "Bengali"],
  ["ta", "Tamil"],
  ["te", "Telugu"],
  ["mr", "Marathi"],
  ["gu", "Gujarati"],
  ["kn", "Kannada"],
  ["ml", "Malayalam"],
  ["pa", "Punjabi"],
  ["ur", "Urdu"],
  ["ar", "Arabic"],
  ["id", "Indonesian"],
  ["es", "Spanish"],
  ["pt", "Portuguese"],
  ["fr", "French"],
  ["de", "German"],
] as const;

function timezones(current: string): string[] {
  const zones = new Set(Intl.supportedValuesOf("timeZone"));
  zones.add("UTC");
  zones.add(current);
  return [...zones].sort();
}

function browserTimezone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return null;
  }
}

/** FR-ACC-03 / UX-SCR-07 (Workspace): name, URL, timezone, reply language and the automation
 * disclosure line (FR-AUT-11); for owners, the danger zone that deletes the workspace
 * (FR-ACC-05). C-066: cards, a sticky save bar, and a summary of the workspace beside them. */
export default function WorkspaceSettingsPage() {
  useDocumentTitle("Workspace settings");
  const current = useCurrentWorkspace();
  const workspace = useWorkspace(current.id);
  if (workspace.isPending) return <PageSkeleton rows={3} />;
  if (workspace.isError) return <ErrorState error={workspace.error} onRetry={() => void workspace.refetch()} />;
  return (
    <SettingsFrame
      header={
        <SettingsPageHeader
          title="Workspace"
          description="Its name and address, the timezone schedules use, the language AI replies in, and how automated messages identify themselves."
        />
      }
    >
      <WorkspaceForm workspace={workspace.data} canEdit={current.role !== "agent"} />
    </SettingsFrame>
  );
}

function WorkspaceForm({ workspace, canEdit }: { workspace: Workspace; canEdit: boolean }) {
  const router = useRouter();
  const update = useUpdateWorkspace(workspace.id);
  const zones = useMemo(() => timezones(workspace.timezone), [workspace.timezone]);
  const suggested = browserTimezone();
  const [saveError, setSaveError] = useState<string | null>(null);

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: formValues(workspace),
  });
  const { errors, isDirty } = form.formState;
  const timezone = useWatch({ control: form.control, name: "timezone" });
  const disclosureOn = useWatch({ control: form.control, name: "disclosure_on" });
  const disclosure = useWatch({ control: form.control, name: "automation_disclosure" });
  const name = useWatch({ control: form.control, name: "name" });
  const postsNeedApproval = useWatch({ control: form.control, name: "posts_need_approval" });

  const onSubmit = form.handleSubmit((values) => {
    setSaveError(null);
    const changes: WorkspacePatch = {};
    const dirty = form.formState.dirtyFields;
    for (const key of ["name", "slug", "timezone", "reply_language"] as const) {
      if (dirty[key]) changes[key] = values[key];
    }
    if (dirty.posts_need_approval) changes.posts_need_approval = values.posts_need_approval;
    if (dirty.disclosure_on || dirty.automation_disclosure) {
      changes.automation_disclosure = values.disclosure_on ? values.automation_disclosure : null;
    }
    update.mutate(changes, {
      onSuccess: (saved) => {
        form.reset(formValues(saved));
        toast.success("Workspace settings saved");
        if (saved.slug !== workspace.slug) router.replace(`/w/${saved.slug}/settings/workspace`);
      },
      onError: (error) => {
        if (error instanceof ApiError && error.errors.length > 0) {
          const other: string[] = [];
          for (const field of error.errors) {
            if (field.field in values) form.setError(field.field as keyof Values, { message: field.message });
            else other.push(field.message);
          }
          setSaveError(other.length > 0 ? other.join(" ") : "Check the highlighted fields.");
          return;
        }
        setSaveError(errorMessage(error));
      },
    });
  });

  return (
    <>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] xl:items-start">
        <div className="min-w-0 space-y-6">
          <form onSubmit={onSubmit} noValidate aria-label="Workspace settings">
            <SettingsCard
              id="general"
              icon={<Building2 />}
              title="General information"
              description="How this workspace is named, addressed and scheduled."
            >
              <FieldGroup className="gap-6">
                <Field id="name" disabled={!canEdit}>
                  <FieldLabelRow counter={`${name.length} / ${NAME_MAX}`}>Workspace name</FieldLabelRow>
                  <Input id="name" maxLength={NAME_MAX} size="xl" {...form.register("name")} />
                  <FieldError>{errors.name?.message}</FieldError>
                </Field>

                <Field id="slug" disabled={!canEdit}>
                  <FieldLabel>URL</FieldLabel>
                  {/* One field in two parts: the wrapper draws the focus outline, ring border and raised fill
                      while its input has focus (DESIGN_SYSTEM §8.3, like ChipInput); the input draws none. */}
                  <div className="flex h-10 items-stretch overflow-hidden rounded-lg border border-line-control bg-field-input has-[input:focus-visible]:border-brand has-[input:focus-visible]:bg-raised has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-offset-2 has-[input:focus-visible]:outline-brand has-[input[aria-invalid=true]]:border-danger">
                    <span className="flex items-center border-r border-line bg-hover px-3 text-sm text-fg-secondary" aria-hidden>
                      …/w/
                    </span>
                    <Input
                      id="slug"
                      aria-describedby="slug-prefix"
                      size="xl"
                      className="h-full rounded-none border-0 bg-transparent focus-visible:bg-transparent focus-visible:outline-none"
                      {...form.register("slug")}
                    />
                  </div>
                  <span id="slug-prefix" className="sr-only">
                    The address after /w/
                  </span>
                  <FieldDescription>Changing it changes the address of every page in this workspace.</FieldDescription>
                  <FieldError>{errors.slug?.message}</FieldError>
                </Field>

                <Field id="timezone" disabled={!canEdit}>
                  <FieldLabel>Timezone</FieldLabel>
                  <Controller
                    control={form.control}
                    name="timezone"
                    render={({ field }) => (
                      <Select value={field.value} onValueChange={field.onChange} disabled={!canEdit}>
                        <FieldControl id="timezone">
                          <SelectTrigger size="xl" className="w-full">
                            <SelectValue />
                          </SelectTrigger>
                        </FieldControl>
                        <SelectContent>
                          {zones.map((zone) => (
                            <SelectItem key={zone} value={zone}>
                              {zone.replaceAll("_", " ")}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    )}
                  />
                  {canEdit && suggested && suggested !== timezone ? (
                    // A raw button, not Button variant="link": the zone name can be long, and Button
                    // keeps its label on one line. The global focus outline; 40 px on touch.
                    <button
                      type="button"
                      className="mt-2 inline-flex items-center rounded-md text-left text-sm text-brand-fg underline-offset-4 hover:underline pointer-coarse:min-h-10"
                      onClick={() => form.setValue("timezone", suggested, { shouldDirty: true })}
                    >
                      Use your browser&apos;s timezone ({suggested.replaceAll("_", " ")})
                    </button>
                  ) : null}
                  <FieldDescription>Scheduling screens show and accept times in this timezone.</FieldDescription>
                  <FieldError>{errors.timezone?.message}</FieldError>
                </Field>

                <Field id="reply_language" disabled={!canEdit}>
                  <FieldLabel>Default reply language</FieldLabel>
                  <Controller
                    control={form.control}
                    name="reply_language"
                    render={({ field }) => (
                      <Select value={field.value} onValueChange={field.onChange} disabled={!canEdit}>
                        <FieldControl id="reply_language">
                          <SelectTrigger size="xl" className="w-full">
                            <SelectValue />
                          </SelectTrigger>
                        </FieldControl>
                        <SelectContent>
                          {LANGUAGES.map(([code, label]) => (
                            <SelectItem key={code} value={code}>
                              {label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    )}
                  />
                  <FieldDescription>
                    The language AI replies use. With Customer&apos;s language, the AI replies in the language the customer wrote in.
                  </FieldDescription>
                  <FieldError>{errors.reply_language?.message}</FieldError>
                </Field>

                <CardInset className="space-y-4">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-1">
                      <Label htmlFor="disclosure_on" className="flex items-center gap-2">
                        <Bot className="size-4 text-brand-fg" aria-hidden />
                        Say when a message is automated
                      </Label>
                      <p id="disclosure-hint" className="text-xs text-fg-secondary">
                        Adds a short line to messages sent by automations and AI auto replies. Some places require bots to
                        identify themselves. It counts toward Instagram&apos;s 1,000-byte limit.
                      </p>
                    </div>
                    <Controller
                      control={form.control}
                      name="disclosure_on"
                      render={({ field }) => (
                        <Switch
                          id="disclosure_on"
                          aria-describedby="disclosure-hint"
                          checked={field.value}
                          disabled={!canEdit}
                          onCheckedChange={(on) => {
                            field.onChange(on);
                            if (on && !form.getValues("automation_disclosure")) {
                              form.setValue("automation_disclosure", DEFAULT_DISCLOSURE, { shouldDirty: true });
                            }
                          }}
                        />
                      )}
                    />
                  </div>
                  {disclosureOn ? (
                    <>
                      <Field id="automation_disclosure" disabled={!canEdit}>
                        <FieldLabelRow counter={`${disclosure.length} / ${DISCLOSURE_MAX}`}>Line to add</FieldLabelRow>
                        <Input
                          id="automation_disclosure"
                          maxLength={DISCLOSURE_MAX}
                          size="xl"
                          {...form.register("automation_disclosure")}
                        />
                        <FieldError>{errors.automation_disclosure?.message}</FieldError>
                      </Field>
                      <DisclosurePreview line={disclosure.trim()} />
                    </>
                  ) : null}
                </CardInset>

                {canEdit ? null : (
                  <p className="text-sm text-fg-secondary">Only owners and admins can change these settings.</p>
                )}
              </FieldGroup>
            </SettingsCard>
            {/* GR-48: owner feedback asked for a choice of two, not an on/off switch. */}
            <SettingsCard
              id="posting"
              icon={<CalendarCheck />}
              title="Posting"
              description="Whether posts that team members schedule go out on their own."
              className="mt-6"
            >
              <Field id="posts_need_approval" disabled={!canEdit}>
                <FieldLabel id="posts-need-approval-label">When an agent schedules a post</FieldLabel>
                <Controller
                  control={form.control}
                  name="posts_need_approval"
                  render={({ field }) => (
                    <ToggleGroup
                      size="xl"
                      value={field.value ? "approve" : "auto"}
                      onValueChange={(value: string) => {
                        if (value) field.onChange(value === "approve");
                      }}
                      disabled={!canEdit}
                      aria-labelledby="posts-need-approval-label"
                      aria-describedby="posts-need-approval-hint"
                      className="w-full sm:w-auto"
                    >
                      <ToggleGroupItem value="auto">Post automatically</ToggleGroupItem>
                      <ToggleGroupItem value="approve">Approve before posting</ToggleGroupItem>
                    </ToggleGroup>
                  )}
                />
                <FieldDescription id="posts-need-approval-hint">
                  {postsNeedApproval
                    ? "Posts that team members schedule wait until an owner or admin approves them."
                    : "Owners and admins schedule posts. Agents can write posts only when approval is on."}
                </FieldDescription>
              </Field>
            </SettingsCard>
          </form>
          <DeleteWorkspace />
        </div>
        <WorkspaceSummary workspace={workspace} />
      </div>
      {canEdit ? (
        <SaveBar
          dirty={isDirty}
          saving={update.isPending}
          error={saveError}
          onReset={() => {
            setSaveError(null);
            form.reset(formValues(workspace));
          }}
          onSave={() => void onSubmit()}
        />
      ) : null}
    </>
  );
}

/** What an automated message looks like with the line added (services/automations/render.py:
 * the text, a blank line, then the disclosure). */
function DisclosurePreview({ line }: { line: string }) {
  return (
    <div className="space-y-1.5">
      <p className="text-xs font-medium text-fg-secondary">Preview</p>
      <div className="max-w-sm rounded-2xl rounded-bl-md bg-raised px-3.5 py-2.5 text-sm whitespace-pre-line" data-testid="disclosure-preview">
        <span className="text-fg-secondary">Your automated message…</span>
        {line ? (
          <>
            {"\n\n"}
            <span>{line}</span>
          </>
        ) : null}
      </div>
    </div>
  );
}

/** A small true summary (C-066): plan, connected channels, members and when it was created. */
function WorkspaceSummary({ workspace }: { workspace: Workspace }) {
  const accounts = useSocialAccounts(workspace.id);
  const live = (accounts.data ?? []).filter((account) => account.status !== "disconnected");
  const instagram = live.filter((account) => account.platform === "instagram").length;
  const whatsapp = live.filter((account) => account.platform === "whatsapp").length;
  const channels = [
    instagram ? `Instagram (${instagram})` : null,
    whatsapp ? `WhatsApp (${whatsapp})` : null,
  ].filter(Boolean);
  return (
    <SettingsCard id="summary" icon={<ListChecks />} title="At a glance" className="xl:sticky xl:top-6">
      <dl className="divide-y divide-line-subtle text-sm">
        <SummaryRow label="Plan">{PLAN_NAME[workspace.plan]}</SummaryRow>
        <SummaryRow label="Connected channels">
          {accounts.isPending ? "…" : channels.length > 0 ? channels.join(", ") : "None yet"}
        </SummaryRow>
        <SummaryRow label="Members">{workspace.member_count}</SummaryRow>
        <SummaryRow label="Created">{billingDate(workspace.created_at, workspace.timezone)}</SummaryRow>
      </dl>
      <p className="mt-4 flex items-start gap-2 text-xs text-fg-secondary">
        <Link2 className="mt-0.5 size-3.5 shrink-0" aria-hidden />
        <span>
          Address: <span className="break-all text-fg">/w/{workspace.slug}</span>
        </span>
      </p>
    </SettingsCard>
  );
}

function SummaryRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2.5 first:pt-0 last:pb-0">
      <dt className="text-fg-secondary">{label}</dt>
      <dd className="text-right font-medium tabular-nums">{children}</dd>
    </div>
  );
}

function formValues(workspace: Workspace): Values {
  return {
    name: workspace.name,
    slug: workspace.slug,
    timezone: workspace.timezone,
    reply_language: workspace.reply_language,
    disclosure_on: !!workspace.automation_disclosure,
    automation_disclosure: workspace.automation_disclosure ?? "",
    posts_need_approval: workspace.posts_need_approval ?? false,
  };
}

/** A Field's label with its character counter on the right. */
function FieldLabelRow({ counter, children }: { counter: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <FieldLabel>{children}</FieldLabel>
      <span className="text-xs text-fg-secondary tabular-nums" aria-hidden>
        {counter}
      </span>
    </div>
  );
}
