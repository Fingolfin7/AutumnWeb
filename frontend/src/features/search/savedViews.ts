import { bootstrap } from "@/bootstrap";

/* Named filter views, saved on this device for the signed-in account and
   shared by Sessions, Charts and Insights. The three pages already read the
   same URL parameters (search, dates, context, tags, projects...), so a view
   is just those parameters. Opened on a page that doesn't use one of them (the
   note filter on Charts, a project name on Sessions), that part is left out
   and the page says so. */

export type ViewPage = "sessions" | "charts" | "insights";

export interface SavedView {
  id: string;
  name: string;
  /** The filters as URL parameters (shared names). */
  query: string;
  from: ViewPage;
  savedAt: string;
}

const LIST_KEYS = ["tags", "include_projects", "exclude_projects"] as const;

/* What each page reads. */
const PAGE_KEYS: Record<ViewPage, readonly string[]> = {
  sessions: ["search", "order", "similarity", "start_date", "end_date", "context", "note_snippet", ...LIST_KEYS],
  charts: ["search", "related", "similarity", "start_date", "end_date", "context", "project_name", ...LIST_KEYS],
  insights: ["search", "related", "similarity", "start_date", "end_date", "context", "note_snippet", "project_name", ...LIST_KEYS],
};
const ALL_KEYS = new Set(Object.values(PAGE_KEYS).flat());

/* In words, for "not used here". */
const LABELS: Record<string, string> = {
  note_snippet: "note filter",
  project_name: "project name filter",
  order: "Best match order",
};

const storageKey = () => `autumn:saved-views:${bootstrap().user.id}`;
const listeners = new Set<() => void>();
let cache: SavedView[] | null = null;

function load(): SavedView[] {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(storageKey()) ?? "[]") as SavedView[];
    return Array.isArray(parsed) ? parsed.filter((view) => view && typeof view.name === "string" && typeof view.query === "string") : [];
  } catch {
    return cache ?? [];
  }
}

function save(views: SavedView[]) {
  cache = views;
  try {
    window.localStorage.setItem(storageKey(), JSON.stringify(views));
  } catch {
    /* storage unavailable: kept for this tab */
  }
  for (const listener of listeners) listener();
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => {
    if (event.key === null || event.key === storageKey()) {
      cache = load();
      for (const listener of listeners) listener();
    }
  });
}

export function savedViews(): SavedView[] {
  if (!cache) cache = load();
  return cache;
}

export function subscribeSavedViews(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** A page's filter parameters in the shared form: known names only, lists
    comma-joined. Sessions always includes related matches with a search, so
    a view saved there says so for the pages where it's a choice. */
export function viewQuery(params: URLSearchParams, from: ViewPage): string {
  const out = new URLSearchParams();
  for (const key of [...ALL_KEYS].sort()) {
    if (!params.has(key)) continue;
    if ((LIST_KEYS as readonly string[]).includes(key)) {
      const ids = params.getAll(key).flatMap((value) => value.split(",")).filter(Boolean);
      if (ids.length) out.set(key, ids.join(","));
    } else {
      const value = params.get(key);
      if (value) out.set(key, value);
    }
  }
  if (from === "sessions" && out.get("search")) out.set("related", "on");
  out.sort();
  return out.toString();
}

/** A view as one page's parameters, and the parts that page doesn't use. */
export function viewForPage(view: Pick<SavedView, "query">, page: ViewPage): { params: URLSearchParams; unused: string[] } {
  const source = new URLSearchParams(view.query);
  const params = new URLSearchParams();
  const unused: string[] = [];
  for (const [key, value] of source) {
    if (PAGE_KEYS[page].includes(key)) params.set(key, value);
    else if (key !== "related") unused.push(LABELS[key] ?? key);
  }
  return { params, unused };
}

/** Save (or, with an existing name, replace) a view. */
export function saveView(name: string, params: URLSearchParams, from: ViewPage): SavedView {
  const trimmed = name.trim();
  const view: SavedView = { id: crypto.randomUUID(), name: trimmed, query: viewQuery(params, from), from, savedAt: new Date().toISOString() };
  const rest = load().filter((existing) => existing.name.toLowerCase() !== trimmed.toLowerCase());
  save([...rest, view].sort((a, b) => a.name.localeCompare(b.name)));
  return view;
}

export function deleteView(id: string) {
  save(load().filter((view) => view.id !== id));
}

/** The saved view these parameters match on this page, if any. */
export function matchingView(views: SavedView[], params: URLSearchParams, page: ViewPage): SavedView | undefined {
  const current = viewQuery(params, page);
  return views.find((view) => viewQuery(viewForPage(view, page).params, page) === current);
}

/** Test hook. */
export function resetSavedViewsForTests() {
  cache = null;
  listeners.clear();
}
