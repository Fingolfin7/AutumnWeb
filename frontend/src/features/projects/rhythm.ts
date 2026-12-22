import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { keys } from "@/api/keys";
import { CHART_STALE, fetchChart } from "@/features/charts/api";
import type { DailySeriesRow } from "@/features/charts/data";
import { localDateKey } from "@/lib/format";

export const WEEKS = 26;

/** Hours per week, oldest first and this week last, for each project worked on in the last half year. */
export function weeklyHours(rows: DailySeriesRow[], today: Date): Map<string, number[]> {
  const monday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - ((today.getDay() + 6) % 7));
  const byProject = new Map<string, number[]>();
  for (const row of rows) {
    const day = new Date(`${row.date.slice(0, 10)}T12:00:00`);
    const ago = Math.ceil((monday.getTime() - day.getTime()) / (7 * 86_400_000));
    const index = WEEKS - 1 - Math.max(0, ago);
    if (index < 0) continue;
    const weeks = byProject.get(row.series) ?? Array<number>(WEEKS).fill(0);
    weeks[index]! += Number(row.hours);
    byProject.set(row.series, weeks);
  }
  return byProject;
}

export function useRhythm(): Map<string, number[]> {
  const today = localDateKey(new Date());
  const from = new Date(`${today}T12:00:00`);
  from.setDate(from.getDate() - WEEKS * 7);
  const query = { chart_type: "stacked_area", start_date: localDateKey(from), end_date: today } as const;
  const { data } = useQuery({ queryKey: keys.reports("rhythm", query), queryFn: () => fetchChart(query as never), staleTime: CHART_STALE });
  return useMemo(() => weeklyHours((data?.data as DailySeriesRow[] | undefined) ?? [], new Date(`${today}T12:00:00`)), [data, today]);
}
