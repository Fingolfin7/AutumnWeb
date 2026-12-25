import { addDays, differenceInCalendarDays, differenceInCalendarMonths, eachDayOfInterval, endOfDay, format, max as latest, min as earliest, startOfMonth, startOfWeek, subDays } from "date-fns";
import type { DailySeriesRow, DailyTotalRow, TallyRow } from "./payloads";
import { paletteColor, token } from "./theme";

/* Shared helpers for the chart builders: "top N + Other" folding, day parsing
   and the time axis. Pure, so the data shaping is unit-tested without a
   canvas. */

/* "Other (n)" is a remainder, not an entity: it stays grey. */
export function otherColor(): string {
  return token("--muted");
}

export function rowColor(row: FoldedRow, index: number): string {
  return row._isOther ? otherColor() : paletteColor(index);
}

/* One hours format for ticks and tooltips. */
export function fmtHours(hours: number): string {
  return `${hours < 10 ? hours.toFixed(1) : Math.round(hours)} h`;
}

/* The value axis of every hours chart: from zero, ticks in hours. */
export const HOURS_AXIS = { beginAtZero: true, ticks: { callback: (value: number | string) => `${value} h` } };

/* The same colour with an alpha channel. */
export function withAlpha(color: string, alpha: number): string {
  const hex = /^#([0-9a-f]{6})$/i.exec(color);
  if (hex) {
    const n = parseInt(hex[1]!, 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
  }
  const hsl = /^hsl\((.+)\)$/i.exec(color);
  if (hsl) return `hsla(${hsl[1]}, ${alpha})`;
  return color;
}

export interface ChartOptions {
  /** profile.default_chart_project_count: how many series before "Other". */
  projectLimit: number;
  /** The selected range (inclusive days), when known: it pins the time axis. */
  range?: Range;
  /** The previous period's payload, for the kinds that draw it in the same chart. */
  previous?: unknown;
  /** [smallest, largest] value across both periods' panels, so they share a scale. */
  extent?: [number, number];
  /** Rings: the series ranking that both periods' panels take their colours from. */
  order?: string[];
}

export interface Range {
  start: string;
  end: string;
}

export function periodDays({ start, end }: Range): number {
  return differenceInCalendarDays(parseDay(end), parseDay(start)) + 1;
}

/* The window of equal length that ends the day before `range` starts, or
   null when the range is backwards. */
export function previousRange(range: Range): Range | null {
  const days = periodDays(range);
  if (days < 1) return null;
  const start = parseDay(range.start);
  return { start: dayKey(subDays(start, days)), end: dayKey(subDays(start, 1)) };
}

export function otherLabel(count: number): string {
  return `Other (${count})`;
}

export type FoldedRow = TallyRow & { _isOther?: true };

/* The top N rows by time, biggest first, with the rest folded into one
   "Other (n)" row. */
export function consolidateTopN(rows: TallyRow[], topN: number): FoldedRow[] {
  /* Always by time, so a project wears the same colour on every kind. */
  const sorted = [...rows].sort((a, b) => b.total_time - a.total_time);
  const top: FoldedRow[] = sorted.slice(0, topN);
  const rest = sorted.slice(topN);
  if (rest.length) {
    top.push({ name: otherLabel(rest.length), total_time: rest.reduce((sum, r) => sum + r.total_time, 0), _isOther: true });
  }
  return top;
}

/* "YYYY-MM-DD" as a local-midnight Date. new Date("2026-10-14") is UTC
   midnight, which the time axis then draws on the previous day anywhere west
   of Greenwich. */
export function parseDay(day: string): Date {
  const [y, m, d] = day.slice(0, 10).split("-").map(Number);
  return new Date(y!, (m ?? 1) - 1, d ?? 1);
}

export function dayKey(date: Date): string {
  return format(date, "yyyy-MM-dd");
}

export type TimeUnit = "day" | "week" | "month" | "year";

/* Axis unit for a span of dates. */
export function getChartUnit(end: Date, start: Date): TimeUnit {
  const days = Math.round((end.getTime() - start.getTime()) / 86_400_000);
  if (days <= 21) return "day";
  if (days <= 90) return "week";
  if (differenceInCalendarMonths(end, start) <= 18) return "month";
  return "year";
}

/* The days a time chart spans: the selected range, else what the data covers. */
export function daySpan(dates: Date[], range?: Range): { min: Date; max: Date } {
  return range ? { min: parseDay(range.start), max: parseDay(range.end) } : { min: earliest(dates), max: latest(dates) };
}

interface SeriesSet {
  /** Series names in draw order; the folded "Other (n)" series is last. */
  names: string[];
  /** Name of the folded series, if there is one. */
  other: string | null;
  /** series -> day -> hours */
  byDay: Record<string, Record<string, number>>;
}

/* Group rows by series and day. With `topN`, series beyond the N biggest
   (by total hours) fold into one "Other (n)" series, drawn last. Without it
   (subproject breakdowns) every series stays, sorted by name. */
export function buildSeries(rows: DailySeriesRow[], topN?: number): SeriesSet {
  const byDay: Record<string, Record<string, number>> = {};
  const totals: Record<string, number> = {};
  for (const { date, series, hours } of rows) {
    const days = (byDay[series] ??= {});
    days[date] = (days[date] ?? 0) + hours;
    totals[series] = (totals[series] ?? 0) + hours;
  }

  let other: string | null = null;
  let names: string[];
  if (topN === undefined) {
    names = Object.keys(byDay).sort((a, b) => a.localeCompare(b));
  } else {
    const ranked = Object.entries(totals).sort((a, b) => b[1] - a[1]);
    const folded = ranked.slice(topN);
    names = ranked.slice(0, topN).map(([name]) => name);
    if (folded.length) {
      other = otherLabel(folded.length);
      const merged: Record<string, number> = {};
      for (const [name] of folded) {
        for (const [day, hours] of Object.entries(byDay[name]!)) merged[day] = (merged[day] ?? 0) + hours;
        delete byDay[name];
      }
      byDay[other] = merged;
      names.push(other);
    }
  }
  return { names, other, byDay };
}

export type Bucket = "day" | "week" | "month";

const TOOLTIP_FORMAT: Record<Bucket, string> = { day: "EEE d MMM", week: "'Week of' d MMM", month: "MMMM yyyy" };

export function bucketOf(day: Date, bucket: Bucket): Date {
  if (bucket === "week") return startOfWeek(day, { weekStartsOn: 1 });
  if (bucket === "month") return startOfMonth(day);
  return day;
}

/* The x axis of the time-series kinds. It spans the selected range when there
   is one (else the data), and names the bucket daily values are summed into:
   the axis unit, so a quarter reads as weekly totals rather than daily
   spikes. `buckets` lists every bucket on the axis, empty ones included. */
export function timeAxis(dates: Date[], range?: Range) {
  const { min, max } = daySpan(dates, range);
  const unit = getChartUnit(max, min);
  const bucket: Bucket = unit === "day" || unit === "week" ? unit : "month";
  const buckets = [...new Set(eachDayOfInterval({ start: min, end: max }).map((day) => dayKey(bucketOf(day, bucket))))];
  return {
    bucket,
    buckets,
    scale: {
      type: "time" as const,
      min: bucketOf(min, bucket).getTime(),
      max: endOfDay(max).getTime(),
      time: { unit, isoWeekday: true, tooltipFormat: TOOLTIP_FORMAT[bucket] },
      ticks: { maxRotation: 0, autoSkipPadding: 16 },
    },
  };
}

/* Hours per bucket of dated rows, each day first moved `shift` days on (to
   lay the previous period over this one). */
export function bucketTotals(rows: DailyTotalRow[], bucket: Bucket, shift = 0): Map<string, number> {
  const totals = new Map<string, number>();
  for (const row of rows) {
    const key = dayKey(bucketOf(addDays(parseDay(row.date), shift), bucket));
    totals.set(key, (totals.get(key) ?? 0) + row.hours);
  }
  return totals;
}
