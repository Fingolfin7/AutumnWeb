import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { keys } from "@/api/keys";
import { useActiveContext } from "@/app/context";
import { fetchChart } from "@/features/charts/api";
import type { ScatterRow } from "@/features/charts/payloads";
import { useHueByName } from "@/lib/hue";
import { localDateKey } from "@/lib/format";

/* Growth rings: a day is one turn of the clock, and each day adds a ring
   outside the last. */
export interface Arc {
  /** Minutes since local midnight. */
  from: number;
  to: number;
  name: string;
  hue: number;
}
export interface Ring {
  day: string;
  arcs: Arc[];
}

const DAY = 1440;
const minuteOf = (date: Date) => date.getHours() * 60 + date.getMinutes() + date.getSeconds() / 60;

/** Session points (end instant and hours) as arcs per local day; a session
    over midnight is cut in two. */
export function arcsByDay(rows: ScatterRow[], hueOf: (name: string) => number | undefined): Map<string, Arc[]> {
  const days = new Map<string, Arc[]>();
  const add = (date: Date, from: number, to: number, name: string) => {
    if (to <= from) return;
    const key = localDateKey(date);
    const list = days.get(key) ?? [];
    list.push({ from, to, name, hue: hueOf(name) ?? 0 });
    days.set(key, list);
  };
  for (const row of rows) {
    const end = new Date(row.x);
    let start = new Date(end.getTime() - Number(row.y) * 3_600_000);
    if (Number.isNaN(start.getTime())) continue;
    while (localDateKey(start) !== localDateKey(end)) {
      add(start, minuteOf(start), DAY, row.series);
      start = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 1);
    }
    add(end, minuteOf(start), minuteOf(end), row.series);
  }
  return days;
}

/** Every day from `first` to `last`, oldest first, worked or not. */
export function ringsBetween(arcs: Map<string, Arc[]>, first: Date, last: Date): Ring[] {
  const rings: Ring[] = [];
  for (let day = new Date(first.getFullYear(), first.getMonth(), first.getDate()); day <= last; day = new Date(day.getFullYear(), day.getMonth(), day.getDate() + 1)) {
    const key = localDateKey(day);
    rings.push({ day: key, arcs: arcs.get(key) ?? [] });
  }
  return rings;
}

/** Noon at the top, midnight at the bottom, evening on the right. */
export function pointAt(minute: number, radius: number, centre: number): [number, number] {
  const angle = ((minute - DAY / 2) / DAY) * 2 * Math.PI;
  return [centre + radius * Math.sin(angle), centre - radius * Math.cos(angle)];
}

export function arcPath(from: number, to: number, radius: number, centre: number): string {
  const end = Math.min(to, from + DAY - 0.5);
  const [x1, y1] = pointAt(from, radius, centre);
  const [x2, y2] = pointAt(end, radius, centre);
  return `M${x1.toFixed(2)} ${y1.toFixed(2)}A${radius} ${radius} 0 ${end - from > DAY / 2 ? 1 : 0} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}

/** The last `days` days, today last. */
export function useRecentRings(days: number): Ring[] {
  const today = localDateKey(new Date());
  const first = new Date(`${today}T12:00:00`);
  first.setDate(first.getDate() - (days - 1));
  return useRings(localDateKey(first), today);
}

/** Every day of a date range in the active context, oldest first. */
export function useRings(from: string, to: string): Ring[] {
  const { contextIdsParam } = useActiveContext();
  const query = { chart_type: "scatter", start_date: from, end_date: to, ...(contextIdsParam ? { context: contextIdsParam } : {}) } as const;
  const { data } = useQuery({
    queryKey: keys.reports("rings", query),
    queryFn: () => fetchChart(query as never),
    staleTime: 5 * 60_000,
  });
  const hueOf = useHueByName();
  return useMemo(
    () => ringsBetween(arcsByDay((data?.data as ScatterRow[] | undefined) ?? [], hueOf), new Date(`${from}T12:00:00`), new Date(`${to}T12:00:00`)),
    [data, from, to, hueOf],
  );
}
