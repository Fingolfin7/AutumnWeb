import type { Commitment, Project, ProjectListQuery, ProjectStatus } from "@/api/types";
import { fixed2, parseSimilarity, similarityScale } from "@/features/search/similarity";

/* ---------------------------------------------------------------- filters */

/* The Projects page keeps its filters in the URL with the same parameter names
   the server-rendered page used, so old bookmarks still open the same view. */
export interface ProjectFilters {
  search: string;
  start_date: string;
  end_date: string;
  /** "" = the header's active context, "all", or a context id. */
  context: string;
  tags: number[];
  projects: number[];
  projectMode: "include" | "exclude";
  /** The Related slider's cutoff; null = the account's default. */
  similarity: number | null;
}

export const emptyFilters: ProjectFilters = {
  search: "",
  start_date: "",
  end_date: "",
  context: "",
  tags: [],
  projects: [],
  projectMode: "exclude",
  similarity: null,
};

export function readFilters(params: URLSearchParams): ProjectFilters {
  const ids = (name: string) =>
    params
      .getAll(name)
      .flatMap((value) => value.split(","))
      .map(Number)
      .filter((n) => Number.isInteger(n) && n > 0);
  const include = ids("include_projects");
  const exclude = ids("exclude_projects");
  return {
    search: (params.get("search") ?? "").trim(),
    start_date: params.get("start_date") ?? "",
    end_date: params.get("end_date") ?? "",
    context: params.get("context") ?? "",
    tags: ids("tags"),
    projects: include.length ? include : exclude,
    projectMode: include.length ? "include" : "exclude",
    similarity: parseSimilarity(params.get("similarity"), similarityScale()),
  };
}

export function writeFilters(state: ProjectFilters): URLSearchParams {
  const params = new URLSearchParams();
  for (const key of ["search", "start_date", "end_date", "context"] as const) {
    if (state[key]) params.set(key, state[key]);
  }
  if (state.tags.length) params.set("tags", state.tags.join(","));
  if (state.projects.length) {
    params.set(state.projectMode === "include" ? "include_projects" : "exclude_projects", state.projects.join(","));
  }
  if (state.search && state.similarity !== null) params.set("similarity", fixed2(state.similarity));
  return params;
}

/* Everything the API can filter or order itself: search (names, descriptions,
   subproject names), the start-date range (inclusive both ends, either end
   alone), context, tags, excluded projects, and the Projects page's
   most-recently-active-first order. Only "only these projects" is left for
   onlyIncluded. */
export function serverQuery(filters: ProjectFilters, activeContextParam: string | undefined): Omit<ProjectListQuery, "limit" | "offset"> {
  const query: Omit<ProjectListQuery, "limit" | "offset"> = { ordering: "last_activity" };
  if (filters.search) query.search = filters.search;
  if (filters.start_date) query.start_date = filters.start_date;
  if (filters.end_date) query.end_date = filters.end_date;
  const context = filters.context === "all" ? undefined : filters.context || activeContextParam;
  if (context) query.context_ids = context;
  if (filters.tags.length) query.tag_ids = filters.tags.join(",");
  if (filters.projectMode === "exclude" && filters.projects.length) query.exclude_project_ids = filters.projects.join(",");
  if (filters.search && filters.similarity !== null) query.similarity = filters.similarity;
  return query;
}

/* The API has no "only these projects" filter (it only excludes), so include
   mode narrows the fetched list here. */
export function onlyIncluded(projects: Project[], filters: ProjectFilters): Project[] {
  if (filters.projectMode !== "include" || !filters.projects.length) return projects;
  const wanted = new Set(filters.projects);
  return projects.filter((project) => wanted.has(project.id));
}

export const STATUS_ORDER: { status: ProjectStatus; label: string }[] = [
  { status: "active", label: "Active" },
  { status: "paused", label: "Paused" },
  { status: "complete", label: "Complete" },
  { status: "archived", label: "Archived" },
];

/* ------------------------------------------------------------- recency */

/** Days without a session before an active project counts as quiet. */
export const QUIET_AFTER_DAYS = 30;

/** Whole days since the project's last session (or its start, if none). */
export function daysIdle(project: Pick<Project, "last_activity" | "start_date">, today = new Date()): number {
  const last = project.last_activity ?? project.start_date;
  const [y = 1970, m = 1, d = 1] = last.split("-").map(Number);
  const then = Date.UTC(y, m - 1, d);
  const now = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.max(0, Math.floor((now - then) / 86_400_000));
}

/** A deadline this close (or already passed) keeps a project in play. */
export const DUE_WITHIN_DAYS = 14;

/** Due within DUE_WITHIN_DAYS days, or overdue. */
export function isDueSoon(project: Pick<Project, "due_date">, today = new Date()): boolean {
  if (!project.due_date) return false;
  const [y = 1970, m = 1, d = 1] = project.due_date.split("-").map(Number);
  const now = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return (Date.UTC(y, m - 1, d) - now) / 86_400_000 <= DUE_WITHIN_DAYS;
}

/* An active project nobody has touched in QUIET_AFTER_DAYS. A project with its
   own active commitment is never quiet (its commitment already tracks it), and
   neither is one overdue or due within DUE_WITHIN_DAYS, so it isn't tidied away
   with the rest. The weekly email applies the same rule (core/services/weekly_email.py). */
export function isQuiet(project: Project, committedIds: Set<number>, today = new Date()): boolean {
  return (
    project.status === "active" &&
    !committedIds.has(project.id) &&
    !isDueSoon(project, today) &&
    daysIdle(project, today) >= QUIET_AFTER_DAYS
  );
}

export interface PastYear {
  year: number;
  projects: Project[];
  minutes: number;
}

export interface ProjectSections {
  /** Active and worked on recently (or carried by a commitment): full cards. */
  current: Project[];
  quiet: Project[];
  paused: Project[];
  /** Complete and archived together, newest year first. */
  past: PastYear[];
  pastCount: number;
}

/* The Projects page shows full cards only for what's in play; everything else
   is a compact row in a folded section. Input order (most recent first) is
   kept inside every section. */
export function sectionProjects(projects: Project[], committedIds: Set<number>, today = new Date()): ProjectSections {
  const sections: ProjectSections = { current: [], quiet: [], paused: [], past: [], pastCount: 0 };
  const years = new Map<number, PastYear>();
  for (const project of projects) {
    if (project.status === "active") {
      (isQuiet(project, committedIds, today) ? sections.quiet : sections.current).push(project);
    } else if (project.status === "paused") {
      sections.paused.push(project);
    } else {
      const year = Number((project.last_activity ?? project.start_date).slice(0, 4));
      let bucket = years.get(year);
      if (!bucket) years.set(year, (bucket = { year, projects: [], minutes: 0 }));
      bucket.projects.push(project);
      bucket.minutes += project.total_minutes;
      sections.pastCount += 1;
    }
  }
  sections.past = [...years.values()].sort((a, b) => b.year - a.year);
  return sections;
}

/** Ids of projects that have their own active commitment. */
export function committedProjectIds(commitments: Commitment[]): Set<number> {
  return new Set(
    commitments.filter((c) => c.aggregation_type === "project" && c.active).map((c) => c.target.id),
  );
}

/* Related = the meaning-based matches the keyword search missed. The API
   answers related=true with keyword matches plus related ones, unlabelled, so
   the related ones are whatever the keyword-only answer lacks. */
export function relatedOnly(withRelated: Project[], direct: Project[]): Project[] {
  const seen = new Set(direct.map((project) => project.id));
  return withRelated.filter((project) => !seen.has(project.id));
}

export interface FilterNames {
  projects: { id: number; name: string }[];
  tags: { id: number; name: string }[];
  contexts: { id: number; name: string }[];
}

export function describeFilters(state: ProjectFilters, lookup: FilterNames) {
  const names = (ids: number[], items: { id: number; name: string }[]) =>
    ids.map((id) => items.find((item) => item.id === id)?.name ?? `#${id}`).join(", ");
  const pills: { label: string; value: string }[] = [];
  if (state.search) pills.push({ label: "Search", value: state.search });
  if (state.start_date) pills.push({ label: "From", value: state.start_date });
  if (state.end_date) pills.push({ label: "To", value: state.end_date });
  if (state.context) {
    pills.push({
      label: "Context",
      value: state.context === "all" ? "All" : (lookup.contexts.find((c) => String(c.id) === state.context)?.name ?? state.context),
    });
  }
  if (state.tags.length) pills.push({ label: "Tags", value: names(state.tags, lookup.tags) });
  if (state.projects.length) {
    pills.push({ label: state.projectMode === "include" ? "Only" : "Excluding", value: names(state.projects, lookup.projects) });
  }
  return pills;
}

/* ------------------------------------------------------------ commitments */

export interface NameLookup {
  tags: Map<number, string>;
  projects: Map<number, string>;
  subprojects: Map<number, string>;
  contexts: Map<number, string>;
}

/* "Include Tags: a, b" lines (core.commitments.build_commitment_rule_lines).
   Empty when the whole scope counts. */
export function commitmentRuleLines(commitment: Commitment, names: NameLookup): string[] {
  const f = commitment.filters;
  const label = (map: Map<number, string>, ids: number[], fallback: string) =>
    ids.map((id) => map.get(id) ?? `${fallback} #${id}`).join(", ");
  const groups: [string, number[], number[], Map<number, string>, string][] = [
    ["Tags", f.include_tag_ids, f.exclude_tag_ids, names.tags, "Tag"],
    ["Projects", f.include_project_ids, f.exclude_project_ids, names.projects, "Project"],
    ["Subprojects", f.include_subproject_ids, f.exclude_subproject_ids, names.subprojects, "Subproject"],
    ["Contexts", f.include_context_ids, f.exclude_context_ids, names.contexts, "Context"],
  ];
  const lines: string[] = [];
  for (const [title, include, exclude, map, fallback] of groups) {
    if (include.length) lines.push(`Include ${title}: ${label(map, include, fallback)}`);
    if (exclude.length) lines.push(`Exclude ${title}: ${label(map, exclude, fallback)}`);
  }
  return lines;
}

/** Subproject ids a commitment's rules mention that are not yet named. */
export function unnamedSubprojectIds(commitments: Commitment[], known: Map<number, string>): number[] {
  const ids = new Set<number>();
  for (const commitment of commitments) {
    for (const id of [...commitment.filters.include_subproject_ids, ...commitment.filters.exclude_subproject_ids]) {
      if (!known.has(id)) ids.add(id);
    }
  }
  return [...ids].sort((a, b) => a - b);
}

/** 3, 3.5, 180 (never "180.0"). */
export function formatNumber(value: number): string {
  return String(Math.round(value * 100) / 100);
}

/** "+12m" / "-180m" / "+3" for bank figures. */
export function formatSigned(value: number, timeBased: boolean): string {
  const rounded = Math.round(value * 100) / 100;
  return `${rounded >= 0 ? "+" : ""}${formatNumber(rounded)}${timeBased ? "m" : ""}`;
}

/* ------------------------------------------------------------------ edits */

export interface ProjectValues {
  name: string;
  description: string;
  status: ProjectStatus;
  context_id: number | null;
  tag_ids: number[];
}

/* Only what changed goes to the server, like the old form's changed_data. */
export function changedFields(original: ProjectValues, next: ProjectValues): Partial<ProjectValues> {
  const patch: Partial<ProjectValues> = {};
  if (next.name !== original.name) patch.name = next.name;
  if (next.description !== original.description) patch.description = next.description;
  if (next.status !== original.status) patch.status = next.status;
  if (next.context_id !== original.context_id) patch.context_id = next.context_id;
  const before = [...original.tag_ids].sort((a, b) => a - b);
  const after = [...next.tag_ids].sort((a, b) => a - b);
  if (before.length !== after.length || before.some((id, index) => id !== after[index])) patch.tag_ids = next.tag_ids;
  return patch;
}
