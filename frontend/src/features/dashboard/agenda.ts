import { localDateKey, parseInstant } from "@/lib/format";
import type { Timeline } from "./api";

type Block = Timeline["lanes"][number]["blocks"][number];

/** One stretch of tracked time on one day's column. */
export interface AgendaBlock {
  key: string;
  block: Block;
  project: Timeline["lanes"][number]["project"];
  /** Minutes since local midnight. */
  from: number;
  to: number;
  /** Side by side with whatever overlaps it. */
  column: number;
  columns: number;
}

export const minuteOfDay = (date: Date) => date.getHours() * 60 + date.getMinutes() + date.getSeconds() / 60;

/** Lay overlapping blocks out side by side, as wide as each cluster allows. */
export function placeBlocks(blocks: Omit<AgendaBlock, "column" | "columns">[]): AgendaBlock[] {
  const sorted = [...blocks].sort((a, b) => a.from - b.from || b.to - a.to);
  const placed: AgendaBlock[] = [];
  let cluster: AgendaBlock[] = [];
  let ends: number[] = [];
  const close = () => {
    for (const item of cluster) item.columns = ends.length;
    cluster = [];
    ends = [];
  };
  for (const item of sorted) {
    if (ends.length && item.from >= Math.max(...ends)) close();
    let column = ends.findIndex((end) => end <= item.from);
    if (column < 0) column = ends.length;
    ends[column] = item.to;
    const entry = { ...item, column, columns: 1 };
    cluster.push(entry);
    placed.push(entry);
  }
  close();
  return placed;
}

/** Each day's blocks. A block over midnight appears on both days, and a
    running one reaches to `now`. */
export function agendaDays(timeline: Timeline, days: string[], now: number): Map<string, AgendaBlock[]> {
  const byDay = new Map<string, Omit<AgendaBlock, "column" | "columns">[]>(days.map((day) => [day, []]));
  for (const lane of timeline.lanes) {
    for (const block of lane.blocks) {
      const start = parseInstant(block.start);
      const end = block.is_live ? new Date(now) : parseInstant(block.end);
      if (!start || !end) continue;
      let from = start;
      while (from < end) {
        const next = new Date(from.getFullYear(), from.getMonth(), from.getDate() + 1);
        const to = next < end ? next : end;
        const day = localDateKey(from);
        byDay.get(day)?.push({ key: `${block.session_id}-${day}`, block, project: lane.project, from: minuteOfDay(from), to: to === next ? 1440 : minuteOfDay(to) });
        from = next;
      }
    }
  }
  return new Map([...byDay].map(([day, blocks]) => [day, placeBlocks(blocks)]));
}

/** Whole hours that hold everything, never fewer than eight. */
export function hoursShown(days: Map<string, AgendaBlock[]>, now: number | null): [number, number] {
  const all = [...days.values()].flat();
  const starts = [...all.map((item) => item.from), ...(now === null ? [] : [now])];
  const ends = [...all.map((item) => item.to), ...(now === null ? [] : [now])];
  if (!starts.length) return [8, 18];
  let first = Math.floor(Math.min(...starts) / 60);
  let last = Math.min(24, Math.ceil(Math.max(...ends) / 60 + 0.25));
  while (last - first < 8) {
    if (first > 0) first -= 1;
    if (last - first < 8 && last < 24) last += 1;
  }
  return [first, last];
}
