import type { Project } from "@/api/types";
import { parseDateish } from "@/lib/format";

/* A project's plan: an optional deadline, a time budget (estimate) and one
   metric with readings. All three are optional and independent. */

export type MetricKind = "latest" | "total";

/** The plan as typed into the form: strings, so half-typed numbers survive. */
export interface PlanValues {
  due_date: string;
  estimate_hours: string;
  metric_on: boolean;
  metric_name: string;
  metric_unit: string;
  metric_kind: MetricKind;
  metric_start: string;
  metric_target: string;
}

export interface PlanPatch {
  due_date?: string | null;
  estimate_minutes?: number | null;
  metric?: { name: string; unit: string; kind: MetricKind; start_value: number | null; target_value: number | null } | null;
}

export const emptyPlan: PlanValues = {
  due_date: "",
  estimate_hours: "",
  metric_on: false,
  metric_name: "",
  metric_unit: "",
  metric_kind: "latest",
  metric_start: "",
  metric_target: "",
};

const text = (value: number | null | undefined) => (value === null || value === undefined ? "" : String(value));

export function planValues(project: Pick<Project, "due_date" | "estimate_minutes" | "metric">): PlanValues {
  const metric = project.metric;
  return {
    due_date: project.due_date ?? "",
    estimate_hours: project.estimate_minutes ? text(Math.round((project.estimate_minutes / 60) * 100) / 100) : "",
    metric_on: !!metric,
    metric_name: metric?.name ?? "",
    metric_unit: metric?.unit ?? "",
    metric_kind: metric?.kind ?? "latest",
    metric_start: text(metric?.start_value),
    metric_target: text(metric?.target_value),
  };
}

const number = (value: string): number | null => {
  const trimmed = value.trim().replace(",", ".");
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : Number.NaN;
};

/** Field errors for the plan, keyed like the API fields. Empty when valid. */
export function planErrors(values: PlanValues): Record<string, string> {
  const errors: Record<string, string> = {};
  const hours = number(values.estimate_hours);
  if (hours !== null && !(hours > 0)) errors.estimate_minutes = "Enter a number of hours above zero.";
  if (values.metric_on) {
    if (!values.metric_name.trim()) errors.metric = "Name the metric, e.g. Weight or Words.";
    else if (Number.isNaN(number(values.metric_start)) || Number.isNaN(number(values.metric_target))) {
      errors.metric = "Start and target must be numbers.";
    }
  }
  return errors;
}

function metricOf(values: PlanValues): PlanPatch["metric"] {
  if (!values.metric_on) return null;
  return {
    name: values.metric_name.trim(),
    unit: values.metric_unit.trim(),
    kind: values.metric_kind,
    start_value: number(values.metric_start),
    target_value: number(values.metric_target),
  };
}

/** Only what changed, in API shape (call planErrors first). */
export function planPatch(original: PlanValues, next: PlanValues): PlanPatch {
  const patch: PlanPatch = {};
  if (next.due_date !== original.due_date) patch.due_date = next.due_date || null;
  const before = number(original.estimate_hours);
  const after = number(next.estimate_hours);
  if (before !== after) patch.estimate_minutes = after === null ? null : Math.round(after * 60);
  if (JSON.stringify(metricOf(original)) !== JSON.stringify(metricOf(next))) patch.metric = metricOf(next);
  return patch;
}

/* --------------------------------------------------------------- display */

export type Tone = "calm" | "soon" | "late";

/** "in 11 days" / "due today" / "3 days late", with a tone for colour. */
export function deadline(due: string, today = new Date()): { days: number; label: string; tone: Tone } {
  const date = parseDateish(due);
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const days = date ? Math.round((date.getTime() - start.getTime()) / 86_400_000) : 0;
  if (days === 0) return { days, label: "due today", tone: "soon" };
  if (days === 1) return { days, label: "due tomorrow", tone: "soon" };
  if (days > 0) return { days, label: `in ${days} days`, tone: days <= 7 ? "soon" : "calm" };
  return { days, label: `${-days} day${days === -1 ? "" : "s"} late`, tone: "late" };
}

/** Share of a time budget used: 0.78 = 78%; over 1 when over budget. */
export function budgetUsed(totalMinutes: number, estimateMinutes: number): number {
  return estimateMinutes > 0 ? totalMinutes / estimateMinutes : 0;
}

/* How far the metric has come toward its target, 0..1 for the bar (null with
   no target). A "latest" metric moves from its start value (or its first
   reading) toward the target, in either direction: losing weight counts. A
   "total" metric fills from zero. */
export function metricProgress(
  kind: MetricKind,
  current: number | null,
  start: number | null,
  target: number | null,
): number | null {
  if (target === null || current === null) return null;
  const from = kind === "total" ? 0 : (start ?? 0);
  if (target === from) return current === target ? 1 : 0;
  return Math.min(1, Math.max(0, (current - from) / (target - from)));
}

/* Where the metric stands against its target, in words. The target's side
   comes from the start (zero for a total): a target below the start counts
   down, so 68 kg against a 70 kg target from 80 is past it, not "2 kg to go". */
export function targetGap(
  kind: MetricKind,
  current: number,
  start: number | null,
  target: number,
  unit: string,
): { label: string; reached: boolean } {
  const from = kind === "total" ? 0 : (start ?? current);
  const left = target < from ? current - target : target - current;
  const goal = `target ${withUnit(target, unit)}`;
  if (Math.abs(left) < 1e-9) return { label: "target reached", reached: true };
  if (left < 0) return { label: `${withUnit(-left, unit)} past the ${goal}`, reached: true };
  return { label: `${withUnit(left, unit)} to go · ${goal}`, reached: false };
}

/** 63.4, 1200, 0.25: at most two decimals, no trailing zeros. */
export function formatValue(value: number): string {
  return String(Math.round(value * 100) / 100);
}

/** "63.4 kg", "1200 pages", but "63%" and "21°" with no space. */
export const withUnit = (value: number, unit: string) =>
  `${formatValue(value)}${!unit ? "" : /^[%°]/.test(unit) ? unit : ` ${unit}`}`;
