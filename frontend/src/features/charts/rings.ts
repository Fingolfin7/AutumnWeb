import { addDays } from "date-fns";
import { dayKey, otherColor, paletteColor, parseDay, type Range } from "./data";
import type { ScatterRow } from "./payloads";

/* "Rings": every day of the range as one turn of a 24-hour clock, the first
   day at the centre, like the cross-section of a tree. It reuses the scatter
   payload (each session's end and hours); only the drawing is new. */

const DAY = 1440;
/* Projects with a colour of their own, all named in the key. */
export const NAMED = 12;

export interface Arc {
  /** Minutes since local midnight. */
  from: number;
  to: number;
  name: string;
}
export interface Ring {
  /** yyyy-MM-dd */
  day: string;
  arcs: Arc[];
}
export interface RingSeries {
  name: string;
  color: string;
  hours: number;
}
export interface RingsModel {
  /** One per day, oldest first, worked or not. */
  rings: Ring[];
  /** Most hours first. */
  series: RingSeries[];
}

function hoursBySeries(rows: ScatterRow[]): [string, number][] {
  const hours = new Map<string, number>();
  for (const row of rows) hours.set(row.series, (hours.get(row.series) ?? 0) + Number(row.y));
  return [...hours].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

/** Series names, most hours first: the order they take their colours in. */
export const rankSeries = (rows: ScatterRow[]) => hoursBySeries(rows).map(([name]) => name);

const minuteOf = (date: Date) => date.getHours() * 60 + date.getMinutes() + date.getSeconds() / 60;

/* Sessions as arcs per local day; one that crosses midnight is cut in two. */
function arcsByDay(rows: ScatterRow[]): Map<string, Arc[]> {
  const days = new Map<string, Arc[]>();
  const add = (day: string, from: number, to: number, name: string) => {
    if (to > from) (days.get(day) ?? days.set(day, []).get(day)!).push({ from, to, name });
  };
  for (const row of rows) {
    const end = new Date(row.x);
    let start = new Date(end.getTime() - Number(row.y) * 3_600_000);
    if (Number.isNaN(start.getTime())) continue;
    while (dayKey(start) !== dayKey(end)) {
      add(dayKey(start), minuteOf(start), DAY, row.series);
      start = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 1);
    }
    add(dayKey(end), minuteOf(start), minuteOf(end), row.series);
  }
  return days;
}

/** `order` is the ranking to colour by, so two periods side by side give a
    project the same colour; by default, this period's own. */
export function buildRings(rows: ScatterRow[], { range, order = rankSeries(rows) }: { range?: Range; order?: string[] }): RingsModel | null {
  const arcs = arcsByDay(rows);
  const worked = [...arcs.keys()].sort();
  if (!worked.length) return null;
  const first = range && range.start < worked[0]! ? range.start : worked[0]!;
  const last = range && range.end > worked.at(-1)! ? range.end : worked.at(-1)!;
  const rings: Ring[] = [];
  for (let day = parseDay(first); dayKey(day) <= last; day = addDays(day, 1)) rings.push({ day: dayKey(day), arcs: arcs.get(dayKey(day)) ?? [] });

  const ranks = new Map([...new Set([...order, ...rankSeries(rows)])].map((name, rank) => [name, rank]));
  return {
    rings,
    series: hoursBySeries(rows).map(([name, hours]) => ({ name, hours, color: ranks.get(name)! < NAMED ? paletteColor(ranks.get(name)!) : otherColor() })),
  };
}

/** Noon at the top, midnight at the bottom, evening on the right. */
export const angleOf = (minute: number) => ((minute - DAY / 2) / DAY) * 2 * Math.PI - Math.PI / 2;

/** The minute of the day at an offset from the centre. */
export const minuteAt = (dx: number, dy: number) => ((Math.atan2(dx, -dy) / (2 * Math.PI)) * DAY + DAY * 1.5) % DAY;
