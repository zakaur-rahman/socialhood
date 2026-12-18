"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import type { BrandProfileSuggestion, BrandTone, EmojiPolicy } from "@/lib/api/types";
import { EMOJI_OPTIONS, TONE_OPTIONS } from "@/lib/ai/format";

/** The brand voice fields the AI can draft (GR-49), as the form holds them. */
export type ProfileValues = {
  business_name: string;
  business_description: string;
  tone: BrandTone;
  emoji_policy: EmojiPolicy;
  do_list: string[];
  dont_list: string[];
  sign_off: string;
};
type Key = keyof ProfileValues;

const FIELDS: { key: Key; label: string }[] = [
  { key: "business_name", label: "Business name" },
  { key: "business_description", label: "Business description" },
  { key: "tone", label: "Tone" },
  { key: "emoji_policy", label: "Emoji" },
  { key: "do_list", label: "Always" },
  { key: "dont_list", label: "Never" },
  { key: "sign_off", label: "Sign-off" },
];
const LABEL: Record<string, string> = Object.fromEntries(
  [...TONE_OPTIONS, ...EMOJI_OPTIONS].map((o) => [o.value, o.label]),
);

function shown(value: ProfileValues[Key] | null | undefined): string {
  if (Array.isArray(value)) return value.join("; ");
  return value ? (LABEL[value] ?? value) : "";
}

/**
 * GR-49: each drafted field next to the current one, with a checkbox. Empty fields start ticked,
 * filled ones unticked, so applying never overwrites what the owner wrote unless they choose to.
 */
export function BrandProfilePreview({
  suggestion,
  current,
  onApply,
  onDismiss,
}: {
  suggestion: BrandProfileSuggestion;
  current: ProfileValues;
  onApply: (values: Partial<ProfileValues>) => void;
  onDismiss: () => void;
}) {
  const fields = FIELDS.filter(({ key }) => shown(suggestion[key]) !== "");
  const [checked, setChecked] = useState<Set<Key>>(
    () => new Set(fields.filter(({ key }) => shown(current[key]) === "").map(({ key }) => key)),
  );
  const { website_pages: pages, post_captions: captions } = suggestion.sources;
  const read = [
    pages ? `${pages} website ${pages === 1 ? "page" : "pages"}` : null,
    captions ? `${captions} post ${captions === 1 ? "caption" : "captions"}` : null,
  ].filter(Boolean);

  const apply = () => {
    const values: Partial<ProfileValues> = {};
    for (const key of checked) Object.assign(values, { [key]: suggestion[key] });
    onApply(values);
  };

  return (
    <section aria-label="Suggested brand voice" className="space-y-3 rounded-lg border border-line p-4">
      <p className="text-sm text-fg-secondary">Read {read.join(" and ")}. Tick what to use.</p>
      {fields.length === 0 ? (
        <p className="text-sm">Nothing clear enough to suggest. Fill in the form yourself.</p>
      ) : (
        <ul className="space-y-2">
          {fields.map(({ key, label }) => {
            const id = `bp-${key}`;
            return (
              <li key={key}>
                <label htmlFor={id} className="flex cursor-pointer items-start gap-3 text-sm">
                  <Checkbox
                    id={id}
                    className="mt-0.5"
                    checked={checked.has(key)}
                    onCheckedChange={(state) =>
                      setChecked((prev) => {
                        const next = new Set(prev);
                        if (state === true) next.add(key);
                        else next.delete(key);
                        return next;
                      })
                    }
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium">{label}</span>
                    <span className="block">{shown(suggestion[key])}</span>
                    <span className="block text-xs text-fg-secondary">Now: {shown(current[key]) || "empty"}</span>
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={onDismiss}>
          Dismiss
        </Button>
        {fields.length > 0 ? (
          <Button type="button" size="sm" disabled={checked.size === 0} onClick={apply}>
            Apply selected
          </Button>
        ) : null}
      </div>
    </section>
  );
}
