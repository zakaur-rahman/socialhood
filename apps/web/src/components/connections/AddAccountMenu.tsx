"use client";

import { ChevronDown, Plus } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SITE_NAME } from "@/lib/marketing/site";
import { cn } from "@/lib/utils";

import { FacebookGlyph } from "./FacebookGlyph";
import { InstagramGlyph } from "./InstagramGlyph";
import { PLATFORM_LOGO_BG, PlatformGlyph } from "./PlatformGlyph";
import { TelegramGlyph } from "./TelegramGlyph";
import { WhatsAppGlyph } from "./WhatsAppGlyph";
import { YouTubeGlyph } from "./YouTubeGlyph";

function LogoTile({ className, children }: { className: string; children: ReactNode }) {
  return (
    <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-lg text-on-brand", className)}>
      {children}
    </span>
  );
}

/**
 * Connections' one "Add account" button: a menu of the platforms that have a connect flow, each
 * with its mark and a line on what it connects. The actions are the page's own (the Instagram
 * OAuth start, the Facebook Page picker and the WhatsApp Embedded Signup hook); this only presents them. Platforms without a
 * backend aren't listed. Each mark sits on a tile in its platform's own logo colours.
 */
export function AddAccountMenu({
  onInstagram,
  onFacebook,
  onWhatsApp,
  whatsAppConfigured,
  websiteHref,
  busy,
  onYouTube,
  onTelegram,
}: {
  onInstagram: () => void;
  onFacebook: () => void;
  onWhatsApp: () => void;
  whatsAppConfigured: boolean;
  websiteHref: Route;
  busy: boolean;
  /** Only passed while the workspace has YouTube switched on. */
  onYouTube?: () => void;
  /** Only passed while the workspace has Telegram switched on. */
  onTelegram?: () => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button size="lg" loading={busy}>
          <Plus aria-hidden />
          Add account
          <ChevronDown aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-64">
        <DropdownMenuItem onSelect={onInstagram} className="items-center gap-3 py-2">
          <LogoTile className="bg-instagram-logo-gradient">
            <InstagramGlyph className="size-4" />
          </LogoTile>
          <span className="flex flex-col">
            <span className="font-medium">Instagram</span>
            <span className="text-xs text-fg-secondary">Business or creator account, for DMs and comments</span>
          </span>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={onFacebook} className="items-center gap-3 py-2">
          <LogoTile className="bg-facebook-logo">
            <FacebookGlyph className="size-4" />
          </LogoTile>
          <span className="flex flex-col">
            <span className="font-medium">Facebook</span>
            <span className="text-xs text-fg-secondary">A Facebook Page, for Messenger and comments</span>
          </span>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={onWhatsApp} disabled={!whatsAppConfigured} className="items-center gap-3 py-2">
          <LogoTile className="bg-whatsapp-logo">
            <WhatsAppGlyph className="size-4" />
          </LogoTile>
          <span className="flex flex-col">
            <span className="font-medium">WhatsApp</span>
            <span className="text-xs text-fg-secondary">
              {whatsAppConfigured ? "A WhatsApp Business number" : "WhatsApp isn't set up for this app yet"}
            </span>
          </span>
        </DropdownMenuItem>
        <DropdownMenuItem asChild className="items-center gap-3 py-2">
          <Link href={websiteHref}>
            <LogoTile className={PLATFORM_LOGO_BG.web}>
              <PlatformGlyph platform="web" className="size-4" />
            </LogoTile>
            <span className="flex flex-col">
              <span className="font-medium">Website chat</span>
              <span className="text-xs text-fg-secondary">A chat bubble for your website</span>
            </span>
          </Link>
        </DropdownMenuItem>
        {onTelegram ? (
          <DropdownMenuItem onSelect={onTelegram} className="items-center gap-3 py-2">
            <LogoTile className={PLATFORM_LOGO_BG.telegram}>
              <TelegramGlyph className="size-4" />
            </LogoTile>
            <span className="flex flex-col">
              <span className="font-medium">Telegram</span>
              <span className="text-xs text-fg-secondary">The chats of your own Telegram account</span>
            </span>
          </DropdownMenuItem>
        ) : null}
        {onYouTube ? (
          <DropdownMenuItem onSelect={onYouTube} className="items-center gap-3 py-2">
            <LogoTile className="bg-youtube-logo">
              <YouTubeGlyph className="size-4" />
            </LogoTile>
            <span className="flex flex-col">
              <span className="font-medium">YouTube channel</span>
              <span className="text-xs text-fg-secondary">A YouTube channel, to post videos to</span>
            </span>
          </DropdownMenuItem>
        ) : null}
        <DropdownMenuSeparator />
        {/* C-219: Meta's windows use whoever is logged into Facebook in this browser. */}
        <p className="max-w-72 px-2 py-1.5 text-xs text-fg-secondary">
          Facebook and WhatsApp use the Facebook account logged in on this browser. To use another one, log out of
          Facebook first or open {SITE_NAME} in a private window.
        </p>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
