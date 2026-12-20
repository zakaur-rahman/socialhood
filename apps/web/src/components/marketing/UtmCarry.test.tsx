import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { UtmCarry } from "./UtmCarry";

const SIGN_UP = "https://dashboard.example/sign-up";

function page() {
  render(
    <>
      <UtmCarry />
      {/* jsdom can't navigate; stop the click there so only our capture handler matters. */}
      <a href={SIGN_UP} onClick={(event) => event.preventDefault()}>
        Start free
      </a>
      <a href="/pricing" onClick={(event) => event.preventDefault()}>
        Pricing
      </a>
    </>,
  );
}

afterEach(() => window.history.replaceState(null, "", "/"));

describe("UtmCarry (C-228)", () => {
  it("takes the page's campaign tags to a Start free link when it is clicked", () => {
    window.history.replaceState(null, "", "/?utm_source=linkedin&utm_campaign=post1&evil=%3Cx%3E");
    page();
    fireEvent.click(screen.getByText("Start free"));
    expect(screen.getByText("Start free")).toHaveAttribute("href", `${SIGN_UP}?utm_source=linkedin&utm_campaign=post1`);
  });

  it("leaves other links, and every link on an untagged page, as they are", () => {
    window.history.replaceState(null, "", "/?utm_source=linkedin");
    page();
    fireEvent.click(screen.getByText("Pricing"));
    expect(screen.getByText("Pricing")).toHaveAttribute("href", "/pricing");

    window.history.replaceState(null, "", "/");
    fireEvent.click(screen.getByText("Start free"));
    expect(screen.getByText("Start free")).toHaveAttribute("href", SIGN_UP);
  });
});
