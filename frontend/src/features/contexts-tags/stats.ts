import type { Project, ProjectStatus } from "@/api/types";
import { splitMinutes } from "@/lib/format";

/* The numbers in the edit pages' sidebar. */
export interface ProjectSummary {
  total: number;
  statusCounts: Record<ProjectStatus, number>;
  totalMinutes: number;
  averageMinutes: number;
}

export function summarizeProjects(projects: Pick<Project, "status" | "total_minutes" | "session_count">[]): ProjectSummary {
  const statusCounts = { active: 0, paused: 0, complete: 0, archived: 0 };
  let totalMinutes = 0;
  let sessions = 0;
  for (const project of projects) {
    statusCounts[project.status] += 1;
    totalMinutes += project.total_minutes;
    sessions += project.session_count;
  }
  return {
    total: projects.length,
    statusCounts,
    totalMinutes,
    averageMinutes: sessions ? totalMinutes / sessions : 0,
  };
}

/** "(2 active, 1 paused)", or "" when every count is zero. */
export function formatStatusCounts(counts: ProjectSummary["statusCounts"]): string {
  const parts = (["active", "paused", "complete", "archived"] as const)
    .filter((key) => counts[key] > 0)
    .map((key) => `${counts[key]} ${key}`);
  return parts.length ? `(${parts.join(", ")})` : "";
}

/** Every non-zero unit: "1 hour 2 minutes 33 seconds". */
export function formatMinutesFull(minutes: number): string {
  const { days, hours, minutes: m, seconds } = splitMinutes(minutes);
  const unit = (n: number, word: string) => (n > 0 ? [`${n} ${word}${n === 1 ? "" : "s"}`] : []);
  const parts = [...unit(days, "day"), ...unit(hours, "hour"), ...unit(m, "minute"), ...unit(seconds, "second")];
  return parts.length ? parts.join(" ") : "0 seconds";
}

/** The context/tag name rules, checked before the request goes out (the inputs cap the length). */
export function validateName(
  raw: string,
  kind: "context" | "tag",
  others: { id: number; name: string }[],
  selfId?: number,
): string | null {
  const name = raw.trim();
  if (!name) return "This field is required.";
  const clash = others.some((other) => other.id !== selfId && other.name.toLowerCase() === name.toLowerCase());
  return clash ? `You already have a ${kind} with this name.` : null;
}
