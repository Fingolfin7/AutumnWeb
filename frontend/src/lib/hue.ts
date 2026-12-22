import { useCallback } from "react";
import { useAllProjects } from "@/api/meta";
import type { Project } from "@/api/types";

/* Every project has one colour everywhere: the blocks on Today, its rings, its
   rows and the "now" column while its timer runs. There are eight, so projects
   share them, but the active ones avoid each other while any are free. The
   colours themselves are the .hue-N classes in styles/theme.css. */
export const HUES = 8;

type Assigned = { byId: Map<number, number>; byName: Map<string, number> };
const cache = new WeakMap<object, Assigned>();

export function assignHues(projects: Pick<Project, "id" | "name" | "status">[]): Assigned {
  const known = cache.get(projects);
  if (known) return known;
  const byId = new Map<number, number>();
  const taken = new Set<number>();
  for (const { id } of projects.filter((project) => project.status === "active").sort((a, b) => a.id - b.id)) {
    const preferred = Math.abs(id) % HUES;
    let hue = preferred;
    if (taken.size === HUES) taken.clear();
    while (taken.has(hue)) hue = (hue + 1) % HUES;
    taken.add(hue);
    byId.set(id, hue);
  }
  for (const { id } of projects) if (!byId.has(id)) byId.set(id, Math.abs(id) % HUES);
  const assigned = { byId, byName: new Map(projects.map((project) => [project.name, byId.get(project.id)!])) };
  cache.set(projects, assigned);
  return assigned;
}

const NONE: Pick<Project, "id" | "name" | "status">[] = [];

/** `hue(id)` is the project's class name, e.g. "hue-3". */
export function useHue(): (id: number) => string {
  const { byId } = assignHues(useAllProjects().data ?? NONE);
  return useCallback((id: number) => `hue-${byId.get(id) ?? Math.abs(id) % HUES}`, [byId]);
}

/** The same by project name, for reports that only carry names. */
export function useHueByName(): (name: string) => number | undefined {
  const { byName } = assignHues(useAllProjects().data ?? NONE);
  return useCallback((name: string) => byName.get(name), [byName]);
}
