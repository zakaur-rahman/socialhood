import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { BrandProfileSuggestion } from "@/lib/api/types";
import { aiSettings, json, renderWithApi, type Call } from "@/test/api";

import { BrandVoiceCard } from "./BrandVoiceCard";

const toast = vi.hoisted(() => Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const suggestion: BrandProfileSuggestion = {
  business_name: "Maple Bakery",
  business_description: "Sourdough baked daily in Pune.",
  tone: "playful",
  emoji_policy: null,
  do_list: ["Mention the daily bake"],
  dont_list: [],
  sign_off: null,
  sources: { website_pages: 3, post_captions: 1 },
};

describe("Fill in the brand voice from the website and Instagram (GR-49)", () => {
  it("previews the draft, ticks only empty fields, and applies the ticked ones to the form", async () => {
    const user = userEvent.setup();
    const settings = aiSettings({ business_name: "Maple" });
    const saved: unknown[] = [];
    renderWithApi(<BrandVoiceCard wid="w1" settings={settings} workspaceName="Maple" />, {
      handlers: {
        "POST /v1/w/:wid/ai-settings/suggestion": () => json(suggestion),
        "PUT /v1/w/:wid/ai-settings": (call: Call) => {
          saved.push(call.body);
          return json({ ...settings, ...(call.body as object) });
        },
      },
    });
    await user.click(screen.getByRole("button", { name: "Set up" }));
    await user.click(screen.getByRole("button", { name: "Fill in from my website and Instagram" }));

    const preview = await screen.findByRole("region", { name: "Suggested brand voice" });
    expect(preview).toHaveTextContent("Read 3 website pages and 1 post caption.");
    expect(screen.queryByRole("checkbox", { name: /Emoji/ })).toBeNull(); // nothing suggested
    expect(screen.getByRole("checkbox", { name: /Business name/ })).not.toBeChecked(); // already filled
    expect(screen.getByRole("checkbox", { name: /Business description/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Tone/ })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Always/ })).toBeChecked();

    await user.click(screen.getByRole("button", { name: "Apply selected" }));
    expect(screen.queryByRole("region", { name: "Suggested brand voice" })).toBeNull();
    expect(screen.getByRole("textbox", { name: "Business name" })).toHaveValue("Maple");
    expect(screen.getByRole("textbox", { name: "Business description" })).toHaveValue(
      "Sourdough baked daily in Pune.",
    );

    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]).toMatchObject({
      business_name: "Maple",
      business_description: "Sourdough baked daily in Pune.",
      tone: "friendly",
      do_list: ["Mention the daily bake"],
    });
  });
});
