import { describe, expect, it } from "vitest";

import { formatPercent, rateVerdict, rowLabel } from "./insights";

describe("insight words (C-234)", () => {
  it("names a platform's key, and makes an unknown one readable", () => {
    expect(rowLabel("sources", "YT_SEARCH")).toBe("YouTube search");
    expect(rowLabel("sources", "BRAND_NEW_PLACE")).toBe("Brand new place");
    expect(rowLabel("followers", "followers", "youtube")).toBe("Subscribers");
    expect(rowLabel("countries", "IN")).toBe("India");
    expect(rowLabel("countries", "ZZ")).toBe("Unknown");
    // What someone searched is shown as they wrote it.
    expect(rowLabel("search_terms", "MY_SEARCH")).toBe("MY_SEARCH");
  });

  it("calls a rate within a tenth of the typical one the same", () => {
    expect(rateVerdict({ rate: "like_rate", value: 5.4, typical: 5 })).toEqual({ word: "Same", good: null });
    expect(rateVerdict({ rate: "like_rate", value: 4, typical: 5 })).toEqual({ word: "Lower", good: false });
    expect(rateVerdict({ rate: "skip_rate", value: 30, typical: 50 })).toEqual({ word: "Lower", good: true });
    expect(rateVerdict({ rate: "like_rate", value: 4, typical: null })).toBeNull();
  });

  it("keeps two decimals for a small percentage", () => {
    expect(formatPercent(0.044)).toBe("0.04%");
    expect(formatPercent(12.34)).toBe("12.3%");
  });
});
