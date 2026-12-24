/**
 * Words for a post's Insights tab (C-234): the platforms' own keys as labels. The numbers are the
 * API's; nothing is worked out here.
 */
import type { InsightBreakdown, PostInsights, RateComparison } from "@/lib/api/types";

type BreakdownName = InsightBreakdown["name"];

export const BREAKDOWN_TITLE: Record<BreakdownName, string> = {
  sources: "Where views came from",
  search_terms: "YouTube searches that led here",
  external_sites: "Sites and apps that led here",
  playback: "Where it was watched",
  devices: "Devices",
  systems: "Operating systems",
  followers: "Followers and others",
  ads: "Ads and organic views",
  distribution: "Your post and shares of it",
  ages: "Age",
  genders: "Gender",
  countries: "Country",
  regions: "Region",
  cities: "City",
  reactions: "Reactions",
  clicks: "Clicks",
  shared_to: "Where people shared it",
  profile_actions: "What people did on your profile",
};

/** The short name on the control, for breakdowns that share a card. */
export const BREAKDOWN_TAB: Partial<Record<BreakdownName, string>> = {
  sources: "Sources",
  search_terms: "Searches",
  external_sites: "Sites and apps",
  ads: "Ads",
  distribution: "Shares",
  playback: "Places",
  devices: "Devices",
  systems: "Systems",
};

/** Overview shows how people found the post and what they watched it on; Engagement what they did; Audience who they are. */
export const SOURCE_BREAKDOWNS: BreakdownName[] = ["sources", "search_terms", "external_sites", "ads", "distribution"];
export const VIEWING_BREAKDOWNS: BreakdownName[] = ["playback", "devices", "systems"];
export const ENGAGEMENT_BREAKDOWNS: BreakdownName[] = ["reactions", "clicks", "shared_to", "profile_actions"];
export const PEOPLE_BREAKDOWNS: BreakdownName[] = ["ages", "genders", "countries", "regions", "cities"];

const KEY_LABEL: Partial<Record<BreakdownName, Record<string, string>>> = {
  sources: {
    ADVERTISING: "YouTube ads",
    CAMPAIGN_CARD: "Campaign cards",
    END_SCREEN: "End screens",
    EXT_URL: "Other sites and apps",
    HASHTAGS: "Hashtag pages",
    LIVE_REDIRECT: "Live redirects",
    NO_LINK_EMBEDDED: "Embedded players",
    NO_LINK_OTHER: "Direct or unknown",
    NOTIFICATION: "Notifications",
    PLAYLIST: "Playlists",
    PRODUCT_PAGE: "Product pages",
    PROMOTED: "Promotions",
    RELATED_VIDEO: "Suggested videos",
    SHORTS: "Shorts feed",
    SHORTS_CONTENT_LINKS: "Links in Shorts",
    SOUND_PAGE: "Sound pages",
    SUBSCRIBER: "Home and subscriptions",
    VIDEO_REMIXES: "Remixed videos",
    WATCH_WITH: "Watch With",
    YT_CHANNEL: "Channel pages",
    YT_OTHER_PAGE: "Other YouTube pages",
    YT_SEARCH: "YouTube search",
  },
  playback: {
    BROWSE: "Home and browse pages",
    CHANNEL: "Channel page",
    EMBEDDED: "Embedded on other sites",
    EXTERNAL_APP: "Other apps",
    MOBILE: "Mobile",
    SEARCH: "Search results",
    SHORTS_FEED: "Shorts feed",
    WATCH: "Watch page",
    YT_OTHER: "Other YouTube pages",
  },
  devices: { TV: "TV", GAME_CONSOLE: "Game console", UNKNOWN_PLATFORM: "Unknown" },
  systems: { IOS: "iOS", MACINTOSH: "macOS", SMART_TV: "Smart TV", WEBOS: "webOS", KAIOS: "KaiOS", CHROMECAST: "Chromecast", PLAYSTATION: "PlayStation" },
  followers: { followers: "Followers", others: "Not followers" },
  ads: { ads: "From ads", organic: "Organic" },
  distribution: { page_owned: "Your post", shared: "Shares of it" },
  genders: { female: "Women", male: "Men", other: "Not specified" },
  reactions: { like: "Like", love: "Love", wow: "Wow", haha: "Haha", sorry: "Sad", sad: "Sad", anger: "Angry", angry: "Angry" },
  shared_to: {
    ANDROID_SYSTEM_SHARE_DIALOG: "Android share menu",
    COPY_PASTE: "Copied link",
    IOS_SYSTEM_ACTIVITY_DIALOG: "iPhone share menu",
    TEXT_MESSAGE: "Text message",
    TWITTER: "X (Twitter)",
    WHATS_APP: "WhatsApp",
    WHATS_APP_BUSINESS: "WhatsApp Business",
    YOUTUBE_COMMUNITY_POST: "YouTube post",
  },
  profile_actions: { BIO_LINK_CLICKED: "Tapped the link in bio", CALL: "Tapped Call", DIRECTION: "Tapped Directions", EMAIL: "Tapped Email", TEXT: "Tapped Text", OTHER: "Other" },
};

const countries = new Intl.DisplayNames(["en"], { type: "region" });
/** Free text the platform passes on as it is: a search, a site, a place. */
const VERBATIM: BreakdownName[] = ["search_terms", "external_sites", "ages", "cities", "regions"];

/** A row's name: ours for the platform's key, else the key made readable ("GOOGLE_CHAT": "Google chat"). */
export function rowLabel(name: BreakdownName, key: string, platform?: string | null): string {
  if (name === "followers" && platform === "youtube") return key === "followers" ? "Subscribers" : "Not subscribed";
  const known = KEY_LABEL[name]?.[key];
  if (known) return known;
  if (VERBATIM.includes(name)) return key;
  if (name === "countries") {
    if (!/^[A-Z]{2}$/.test(key) || key === "ZZ") return key === "ZZ" ? "Unknown" : key;
    return countries.of(key) ?? key;
  }
  const words = key.replaceAll("_", " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const RATE_LABEL: Record<RateComparison["rate"], string> = {
  skip_rate: "Skip rate",
  avg_view_percent: "Average percent viewed",
  like_rate: "Like rate",
  comment_rate: "Comment rate",
  share_rate: "Share rate",
  save_rate: "Save rate",
};

export const RATE_HINT: Record<RateComparison["rate"], string> = {
  skip_rate: "Views that left in the first 3 seconds",
  avg_view_percent: "How much of the video people watch",
  like_rate: "Likes per 100 views",
  comment_rate: "Comments per 100 views",
  share_rate: "Shares per 100 views",
  save_rate: "Saves per 100 views",
};

export type RateVerdict = { word: "Higher" | "Lower" | "Same"; good: boolean | null };

/** The rate against the typical one. Within a tenth of it counts as the same. */
export function rateVerdict({ rate, value, typical }: RateComparison): RateVerdict | null {
  if (typical === null || typical === undefined) return null;
  if (Math.abs(value - typical) <= typical * 0.1) return { word: "Same", good: null };
  const higher = value > typical;
  return { word: higher ? "Higher" : "Lower", good: rate === "skip_rate" ? !higher : higher };
}

const percent = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const small = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

/** "5.1%"; a small rate keeps two decimals ("0.04%"). */
export function formatPercent(value: number): string {
  return `${(Math.abs(value) < 1 ? small : percent).format(value)}%`;
}

const PLATFORM: Record<string, string> = { youtube: "YouTube", instagram: "Instagram", facebook: "Facebook" };

export function platformName(platform?: string | null): string {
  return PLATFORM[platform ?? ""] ?? "The platform";
}

/** Why the platform's own parts are missing; null when they are there. */
export function statusNote(status: PostInsights["status"], platform?: string | null): string | null {
  const name = platformName(platform);
  if (status === "too_early") return `${name} gives watch time, viewers and traffic sources about two days after a video is published. They'll show here then.`;
  if (status === "permission") return `This account didn't give Amplychat access to its ${name} insights. Reconnect it to see watch time, viewers and more.`;
  if (status === "unavailable") return `${name} didn't answer just now, so some parts are missing. Try again in a minute.`;
  return null;
}
