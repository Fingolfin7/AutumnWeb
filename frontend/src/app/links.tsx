import type { AnchorHTMLAttributes } from "react";
import { Link, matchRoutes } from "react-router";
import { appRoutePatterns } from "./routePatterns";

/* Paths the React router owns. Everything else (login, admin, the MCP OAuth
   screens) must be a real page load, so <AppLink> falls back to a plain
   anchor for those. */
export function isAppPath(href: string): boolean {
  if (!href.startsWith("/") || href.startsWith("//")) return false;
  const path = href.split(/[?#]/)[0] ?? href;
  return matchRoutes(appRoutePatterns.map((path) => ({ path })), path) !== null;
}

type Props = AnchorHTMLAttributes<HTMLAnchorElement> & { href: string; replace?: boolean };

export function AppLink({ href, replace, ...rest }: Props) {
  if (isAppPath(href)) return <Link to={href} replace={replace} {...rest} />;
  return <a href={href} {...rest} />;
}

export const urls = {
  home: () => "/",
  projects: () => "/projects/",
  timers: () => "/timers/",
  recommendationUsage: (days?: number) => `/timers/recommendation-usage/${days ? `?days=${days}` : ""}`,
  startTimer: () => "/start_timer/",
  /* With start/end (exact ISO instants) the form opens on that stretch; with
     next it returns there after saving. */
  logSession: (prefill?: { start: string; end: string; next?: string }) => {
    const query = new URLSearchParams({ mode: "log" });
    if (prefill) {
      query.set("start", prefill.start);
      query.set("end", prefill.end);
      if (prefill.next) query.set("next", prefill.next);
    }
    return `/start_timer/?${query}`;
  },
  stopTimer: (id: number) => `/stop_timer/${id}/`,
  sessions: () => "/sessions/",
  updateSession: (id: number) => `/update_session/${id}/`,
  updateProject: (id: number) => `/update_project/${id}/`,
  updateSubproject: (id: number) => `/update_subproject/${id}/`,
  createProject: () => "/create_project/",
  createSubproject: (projectId: number) => `/create_subproject/${projectId}/`,
  deleteProject: (id: number) => `/delete_project/${id}/`,
  deleteSubproject: (id: number) => `/delete_subproject/${id}/`,
  mergeProjects: () => "/merge_projects/",
  mergeSubprojects: (projectId: number) => `/merge_subprojects/${projectId}/`,
  charts: () => "/charts/",
  insights: () => "/insights/",
  notifications: () => "/settings/notifications/",
  weeklyReview: () => "/review/weekly/",
  contexts: () => "/settings/contexts/",
  updateContext: (id: number) => `/update_context/${id}/`,
  tags: () => "/settings/tags/",
  updateTag: (id: number) => `/update_tag/${id}/`,
  createCommitment: (projectId?: number) => (projectId ? `/create_commitment/${projectId}/` : "/create_commitment/"),
  updateCommitment: (id: number) => `/update_commitment/${id}/`,
  deleteCommitment: (id: number) => `/delete_commitment/${id}/`,
  import: () => "/settings/import/",
  export: () => "/settings/export/",
  profile: () => "/settings/account/",
  settings: (section = "") => `/settings/${section && `${section}/`}`,
  mcpConnections: () => "/mcp/connections/",
  logout: () => "/logout/",
};
