/**
 * Where a sign-up came from (C-228): the campaign tags on the link a visitor arrived by. The site
 * adds them to a "Start free" link when it is clicked (UtmCarry), and the sign-up page saves them on
 * the new Clerk user's unsafe metadata, where the Clerk dashboard shows them. Nothing is kept in the
 * browser (no cookie, no storage), so the promise of no cookie banner holds.
 *
 * Anyone can type these into a URL, and unsafe metadata is writable by the user anyway: they are a
 * marketing hint, never used for anything that matters. Only short plain values are kept.
 */
export const UTM_KEYS = ["utm_source", "utm_medium", "utm_campaign"] as const;
export type UtmKey = (typeof UTM_KEYS)[number];
export type Utm = Partial<Record<UtmKey, string>>;

const VALUE = /^[A-Za-z0-9._~-]{1,64}$/;

type Query = URLSearchParams | Record<string, string | string[] | undefined>;

/** The campaign tags worth keeping from a query: known keys, short plain values; others dropped. */
export function cleanUtm(query: Query): Utm {
  const get = (key: string) => {
    const raw = query instanceof URLSearchParams ? query.get(key) : query[key];
    return Array.isArray(raw) ? raw[0] : raw;
  };
  const utm: Utm = {};
  for (const key of UTM_KEYS) {
    const value = get(key)?.trim();
    if (value && VALUE.test(value)) utm[key] = value;
  }
  return utm;
}

export function hasUtm(utm: Utm): boolean {
  return Object.keys(utm).length > 0;
}

/** A link with the tags added, keeping its own query (redirect_url) and never overwriting a tag it has. */
export function withUtm(href: string, utm: Utm): string {
  if (!hasUtm(utm)) return href;
  const url = new URL(href, "http://relative.invalid");
  for (const [key, value] of Object.entries(utm)) if (!url.searchParams.has(key)) url.searchParams.set(key, value);
  return url.origin === "http://relative.invalid" ? `${url.pathname}${url.search}${url.hash}` : url.toString();
}
