import type { components } from "@/api/schema";
import { withUnit } from "@/features/projects/plan";

export type WeekMetric = components["schemas"]["WeeklyMetric"];

const signed = (value: number, unit: string) => `${value > 0 ? "+" : value < 0 ? "−" : "±"}${withUnit(Math.abs(value), unit)}`;

/* One tracked number's week in words. A total counts what was added, a latest
   value its change. Pace compares the week's movement toward the target with
   what each remaining week needs to reach it by the due date. */
export function describeMetricWeek(row: WeekMetric): {
  change: string;
  usual: string | null;
  standing: string | null;
  pace: { label: string; onPace: boolean } | null;
} {
  const change =
    row.week_change === null
      ? "no readings this week"
      : row.kind === "total"
        ? `${withUnit(row.week_change, row.unit)} added`
        : `${signed(row.week_change, row.unit)} this week`;
  const usual =
    row.usual_change === null
      ? null
      : row.kind === "total"
        ? `usually ${withUnit(row.usual_change, row.unit)} a week`
        : `usually ${signed(row.usual_change, row.unit)} a week`;
  let standing: string | null = null;
  if (row.remaining !== null && row.target !== null) {
    standing =
      Math.abs(row.remaining) < 1e-9
        ? "target reached"
        : row.remaining < 0
          ? `${withUnit(-row.remaining, row.unit)} past the target ${withUnit(row.target, row.unit)}`
          : `${withUnit(row.remaining, row.unit)} to the target ${withUnit(row.target, row.unit)}`;
  }
  let pace: { label: string; onPace: boolean } | null = null;
  if (row.needed_per_week !== null) {
    const moved = row.toward_target ?? 0;
    const onPace = moved >= row.needed_per_week;
    pace = { label: `${onPace ? "on pace" : "behind pace"}, needs ${withUnit(row.needed_per_week, row.unit)} a week`, onPace };
  }
  return { change, usual, standing, pace };
}
