import { arcsByDay, ringsBetween, type Ring } from "@/features/rings/rings";
import { seriesColors } from "./theme";
import { parseDay, type Range } from "./data";
import type { ScatterRow } from "./payloads";

export interface RingSeries {
  name: string;
  color: string;
  hours: number;
}
export interface RingsModel {
  /** One per day, oldest first. */
  rings: Ring[];
  /** Most hours first. */
  series: RingSeries[];
}

/* "Rings": every day of the range as one turn of the clock, the first day at
   the centre. Drawn from the scatter payload, which has each session's end
   and length. */
export function buildRings(rows: ScatterRow[], range?: Range): RingsModel {
  const hours = new Map<string, number>();
  for (const row of rows) hours.set(row.series, (hours.get(row.series) ?? 0) + Number(row.y));
  const names = [...hours.keys()].sort((a, b) => hours.get(b)! - hours.get(a)!);
  const colors = seriesColors(names);
  const arcs = arcsByDay(rows, () => undefined);
  const days = [...arcs.keys()].sort();
  const first = range && range.start > days[0]! ? range.start : days[0]!;
  const last = range && range.end > days.at(-1)! ? range.end : days.at(-1)!;
  return {
    rings: ringsBetween(arcs, parseDay(first), parseDay(last)),
    series: names.map((name, index) => ({ name, color: colors[index]!, hours: hours.get(name)! })),
  };
}
