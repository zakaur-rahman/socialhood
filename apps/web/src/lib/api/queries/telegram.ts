"use client";

import { useMutation } from "@tanstack/react-query";

import { useApi } from "../provider";
import type { TelegramConnectStart } from "../types";
import { unwrap } from "./unwrap";

/** Telegram: the bot's address to open in Telegram, good for an hour. The rest happens there. */
export function useStartTelegramConnect(wid: string) {
  const api = useApi();
  return useMutation<TelegramConnectStart, Error, void>({
    mutationFn: () => unwrap(api.POST("/v1/w/{wid}/social-accounts/telegram/connect", { params: { path: { wid } } })),
  });
}
