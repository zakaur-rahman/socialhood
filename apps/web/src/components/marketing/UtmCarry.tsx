"use client";

import { useEffect } from "react";

import { ctaEvent } from "@/lib/analytics";
import { cleanUtm, hasUtm, withUtm } from "@/lib/marketing/utm";

/**
 * C-228: a "Start free" link takes the page's campaign tags along to the sign-up page, which saves
 * them on the new account. Done when the link is clicked (left, middle or "open in new tab" via the
 * keyboard), from the address bar, so nothing is stored and every link, including ones rendered
 * after hydration, is covered. shortcut: the tags live on the landing page's URL only, so a visitor
 * who first browses to another page arrives untagged; carry them on internal links if that matters.
 */
export function UtmCarry() {
  useEffect(() => {
    const carry = (event: Event) => {
      const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
      const href = link?.getAttribute("href");
      if (!link || !href || !ctaEvent(href)) return;
      const utm = cleanUtm(new URLSearchParams(window.location.search));
      if (hasUtm(utm)) link.setAttribute("href", withUtm(href, utm));
    };
    document.addEventListener("click", carry, true);
    document.addEventListener("auxclick", carry, true);
    return () => {
      document.removeEventListener("click", carry, true);
      document.removeEventListener("auxclick", carry, true);
    };
  }, []);
  return null;
}
