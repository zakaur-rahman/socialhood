"use client";

import { useMutation } from "@tanstack/react-query";

import { useApi } from "../provider";
import type { HelpMessage } from "../types";
import { expectOk } from "./unwrap";

export function useSendHelpMessage(wid: string) {
  const api = useApi();
  return useMutation<void, Error, HelpMessage>({
    mutationFn: (body) => expectOk(api.POST("/v1/w/{wid}/help-messages", { params: { path: { wid } }, body })),
  });
}
