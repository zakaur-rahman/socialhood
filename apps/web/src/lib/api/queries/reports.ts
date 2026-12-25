"use client";

import { queryOptions, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import type { Api } from "../client";
import { useApi } from "../provider";
import type { WeeklyReport } from "../types";
import { keys } from "./keys";
import { unwrap } from "./unwrap";

function weeklyReport(api: Api, client: QueryClient, wid: string, week: string | null, account: string | null) {
  return queryOptions<WeeklyReport, Error>({
    queryKey: keys.weeklyReport(wid, week ?? "latest", account ?? "all"),
    queryFn: async () => {
      const report = await unwrap(
        api.GET("/v1/w/{wid}/reports/weekly", { params: { path: { wid }, query: { ...(week ? { week } : {}), ...(account ? { account_id: account } : {}) } } }),
      );
      // The latest week is also a week of its own: going back to it by date needs no second read.
      if (!week) client.setQueryData(keys.weeklyReport(wid, report.week_start, account ?? "all"), report);
      return report;
    },
    // A finished week hardly changes, so stepping back and forth between weeks reads each once.
    staleTime: 5 * 60_000,
  });
}

/**
 * The weekly report (GR-34): a finished Monday to Sunday against the week before, and the weeks
 * leading up to it. `week` is the Monday (YYYY-MM-DD); without one the API gives the latest
 * finished week. `account` is a connected account's id: every figure is then that account's;
 * without one the report is workspace-wide and carries each account's own numbers. Another week keeps the last report on
 * screen until its own arrives (never another workspace's).
 */
export function useWeeklyReport(wid: string, week: string | null, account: string | null = null) {
  const api = useApi();
  const client = useQueryClient();
  return useQuery({
    ...weeklyReport(api, client, wid, week, account),
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[1] === wid ? previous : undefined),
  });
}

/** Reads a week's report ahead of the click, when the button for it is pointed at or focused. */
export function usePrefetchWeeklyReport(wid: string, account: string | null) {
  const api = useApi();
  const client = useQueryClient();
  return (week: string) => void client.prefetchQuery(weeklyReport(api, client, wid, week, account));
}
