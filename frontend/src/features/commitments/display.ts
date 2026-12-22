import type { Commitment } from "@/api/types";

/* Number and date display shared by the commitment pages. */

/** "14 Oct 2026" */
export function dayMonthYear(value: string | Date): string {
  const date = typeof value === "string" ? new Date(value) : value;
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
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

/** Where the old views sent you after a commitment write. */
export function redirectFor(c: Pick<Commitment, "aggregation_type" | "target">): string {
  return c.aggregation_type === "project" ? `/update_project/${c.target.id}/` : "/";
}

/** Today as yyyy-mm-dd in the profile's timezone (Django's `localdate`), falling back to the browser's. */
export function todayIn(timeZone: string | undefined): string {
  const now = new Date();
  try {
    return now.toLocaleDateString("en-CA", { timeZone });
  } catch {
    return now.toLocaleDateString("en-CA");
  }
}
