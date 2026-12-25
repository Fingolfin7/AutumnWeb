import { addDays, addMonths, differenceInCalendarDays, format } from "date-fns";
import { bucketOf, dayKey, fmtHours, parseDay, type Bucket, type ChartOptions } from "./data";
import type { DailySeriesRow } from "./payloads";
import { paletteColor } from "./theme";

/* "Projects over time": one lane per series, one cell per week (or month) in
   which it was worked on. It reuses the stacked-area payload (daily rows of
   series + hours), so it asks the server for that and only the drawing is
   new. Pure, so the bucketing is unit-tested without a DOM. */

/* A span of about six months or less reads best by week; longer by month. */
const WEEKLY_MAX_DAYS = 186;

export interface LaneCell {
  /** Index into LanesModel.buckets. */
  index: number;
  hours: number;
}

export interface Lane {
  name: string;
  color: string;
  /** Hours across the whole range. */
  total: number;
  cells: LaneCell[];
}

export interface LaneTick {
  index: number;
  label: string;
}

export interface LanesModel {
  bucket: Extract<Bucket, "week" | "month">;
  /** First day (yyyy-MM-dd) of every bucket on the axis, empty ones included. */
  buckets: string[];
  /** Earliest first activity on top. */
  lanes: Lane[];
  /** The busiest cell of any lane: one scale for every lane, so lanes compare. */
  max: number;
  ticks: LaneTick[];
}

export function buildLanes(rows: DailySeriesRow[], { range, subprojects }: Pick<ChartOptions, "range"> & { subprojects: boolean }): LanesModel | null {
  const worked = rows.filter((row) => row.hours > 0);
  if (!worked.length) return null;

  const days = worked.map((row) => parseDay(row.date).getTime());
  let min = new Date(Math.min(...days));
  let max = new Date(Math.max(...days));
  if (range) {
    const start = parseDay(range.start);
    const end = parseDay(range.end);
    if (start < min) min = start;
    if (end > max) max = end;
  }

  const bucket = differenceInCalendarDays(max, min) + 1 <= WEEKLY_MAX_DAYS ? "week" : "month";
  const buckets: string[] = [];
  const indexOf = new Map<string, number>();
  for (let day = bucketOf(min, bucket); day <= max; day = bucket === "week" ? addDays(day, 7) : addMonths(day, 1)) {
    indexOf.set(dayKey(day), buckets.length);
    buckets.push(dayKey(day));
  }

  const cells = new Map<string, Map<number, number>>();
  const totals = new Map<string, number>();
  for (const row of worked) {
    const index = indexOf.get(dayKey(bucketOf(parseDay(row.date), bucket)))!;
    const lane = cells.get(row.series) ?? cells.set(row.series, new Map()).get(row.series)!;
    lane.set(index, (lane.get(index) ?? 0) + row.hours);
    totals.set(row.series, (totals.get(row.series) ?? 0) + row.hours);
  }

  /* A series wears the colour it has in the other charts: its rank by total
     time for projects, its place by name for a subproject breakdown. */
  const names = [...totals.keys()].sort((a, b) => (subprojects ? 0 : totals.get(b)! - totals.get(a)!) || a.localeCompare(b));
  const lanes: Lane[] = names.map((name, rank) => ({
    name,
    color: paletteColor(rank),
    total: totals.get(name)!,
    cells: [...cells.get(name)!].map(([index, hours]) => ({ index, hours })).sort((a, b) => a.index - b.index),
  }));
  lanes.sort((a, b) => a.cells[0]!.index - b.cells[0]!.index || b.total - a.total || a.name.localeCompare(b.name));

  return {
    bucket,
    buckets,
    lanes,
    max: Math.max(...lanes.flatMap((lane) => lane.cells.map((cell) => cell.hours))),
    ticks: laneTicks(buckets, bucket),
  };
}

/* A label where a month starts (the year with the first and every January). */
function laneTicks(buckets: string[], bucket: LanesModel["bucket"]): LaneTick[] {
  const ticks: LaneTick[] = [];
  let lastMonth = "";
  buckets.forEach((key, index) => {
    const month = key.slice(0, 7);
    if (month === lastMonth) return;
    lastMonth = month;
    const day = parseDay(key);
    const withYear = !ticks.length || day.getMonth() === 0;
    ticks.push({ index, label: format(day, withYear ? (bucket === "week" ? "MMM yyyy" : "MMM ’yy") : "MMM") });
  });
  return ticks;
}

export function cellTitle(model: LanesModel, lane: Lane, cell: LaneCell): string {
  const start = parseDay(model.buckets[cell.index]!);
  const when = model.bucket === "week" ? `Week of ${format(start, "d MMM yyyy")}` : format(start, "MMMM yyyy");
  return `${lane.name} · ${when} · ${fmtHours(cell.hours)}`;
}
