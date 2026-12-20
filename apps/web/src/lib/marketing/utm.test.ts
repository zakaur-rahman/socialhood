import { describe, expect, it } from "vitest";

import { cleanUtm, hasUtm, withUtm } from "./utm";

describe("campaign tags (C-228)", () => {
  it("keeps the three known tags with short plain values", () => {
    const query = new URLSearchParams("utm_source=linkedin&utm_medium=social&utm_campaign=post-1&utm_term=x&ref=y");
    expect(cleanUtm(query)).toEqual({ utm_source: "linkedin", utm_medium: "social", utm_campaign: "post-1" });
  });

  it("drops values anyone could abuse: markup, spaces, empty or too long", () => {
    const long = "a".repeat(65);
    const query = new URLSearchParams({
      utm_source: "<script>",
      utm_medium: "two words",
      utm_campaign: long,
    });
    expect(cleanUtm(query)).toEqual({});
    expect(cleanUtm({ utm_source: "", utm_campaign: "a".repeat(64) })).toEqual({ utm_campaign: "a".repeat(64) });
  });

  it("reads Next's searchParams object, taking the first of a repeated tag", () => {
    expect(cleanUtm({ utm_source: ["reddit", "x"], utm_medium: undefined })).toEqual({ utm_source: "reddit" });
  });

  it("adds tags to a sign-up link, keeping its own query and any tag it already has", () => {
    const utm = { utm_source: "linkedin", utm_campaign: "post1" };
    expect(withUtm("https://dashboard.example/sign-up?redirect_url=%2Fapp%3Fplan%3Dpro", utm)).toBe(
      "https://dashboard.example/sign-up?redirect_url=%2Fapp%3Fplan%3Dpro&utm_source=linkedin&utm_campaign=post1",
    );
    expect(withUtm("/sign-up?utm_source=email", utm)).toBe("/sign-up?utm_source=email&utm_campaign=post1");
    expect(withUtm("/sign-up", {})).toBe("/sign-up");
    expect(hasUtm({})).toBe(false);
  });
});
