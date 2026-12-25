import type { Commitment } from "@/api/types";

/** Whole values keep one decimal: "-180.0". */
export function floatText(value: number): string {
  const rounded = Math.round(value * 100) / 100;
  return Number.isInteger(rounded) ? rounded.toFixed(1) : String(rounded);
}

export const signed = (value: number, text: string = String(value)) => (value >= 0 ? `+${text}` : text);

/** "+12m" / "-180m" / "+3" for bank figures. */
export function formatSigned(value: number, timeBased: boolean): string {
  const rounded = Math.round(value * 100) / 100;
  return `${rounded >= 0 ? "+" : ""}${rounded}${timeBased ? "m" : ""}`;
}

/** "Oct 12" */
export const monthDay = (value: string) =>
  new Date(value).toLocaleDateString("en-US", { month: "short", day: "2-digit" });

/** "Oct 19, 2026" */
export const monthDayYear = (value: string) =>
  new Date(value).toLocaleDateString("en-US", { month: "short", day: "2-digit", year: "numeric" });

/** "14 Oct 2026" */
export function dayMonthYear(value: string): string {
  const date = new Date(value);
  return `${String(date.getDate()).padStart(2, "0")} ${date.toLocaleDateString("en-US", { month: "short" })} ${date.getFullYear()}`;
}

export function progressOf(c: Commitment) {
  const period = c.current_period;
  return {
    actual: period.accrued,
    target: period.target,
    percentage: period.percentage ?? 0,
    status: period.status ?? "behind",
    surplus: c.current_surplus,
  };
}

/** Where a commitment write leaves you. */
export function redirectFor(c: Pick<Commitment, "aggregation_type" | "target">): string {
  return c.aggregation_type === "project" ? `/update_project/${c.target.id}/` : "/";
}
