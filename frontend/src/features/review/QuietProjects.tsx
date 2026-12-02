import { useMemo, useState } from "react";
import { api, unwrap } from "@/api/client";
import { errorMessage } from "@/api/errors";
import { useAllProjects } from "@/api/meta";
import { useInvalidate } from "@/api/sync";
import type { Project, ProjectStatus } from "@/api/types";
import { AppLink, urls } from "@/app/links";
import { useToast } from "@/app/toasts";
import { conflictCurrent } from "@/features/projects/forms";
import { useCommitments } from "@/features/projects/api";
import { QUIET_AFTER_DAYS, committedProjectIds, daysIdle, isQuiet } from "@/features/projects/logic";
import { formatJournalDuration, formatShortDate } from "@/lib/format";

type Action = { status: Exclude<ProjectStatus, "active">; label: string; done: string };
const ACTIONS: Action[] = [
  { status: "paused", label: "Pause", done: "Paused" },
  { status: "complete", label: "Mark complete", done: "Marked complete" },
  { status: "archived", label: "Archive", done: "Archived" },
];

const plural = (count: number) => (count === 1 ? "" : "s");

/** Quiet projects, most idle first. */
export function quietProjects(projects: Project[], committed: Set<number>, today = new Date()): Project[] {
  return projects
    .filter((project) => isQuiet(project, committed, today))
    .sort((a, b) => daysIdle(b, today) - daysIdle(a, today) || a.name.localeCompare(b.name));
}

async function setStatus(project: Project, status: ProjectStatus) {
  const patch = (version?: number) =>
    unwrap(
      api.PATCH("/api/v2/projects/{project_id}", {
        params: { path: { project_id: project.id }, header: { "If-Match": version } },
        body: { status },
      }),
    );
  try {
    return await patch(project.version);
  } catch (error) {
    // Changed elsewhere meanwhile: retry once on the current version unless it was already moved on.
    const current = conflictCurrent<Project>(error);
    if (!current || current.status !== "active") throw error;
    return patch(current.version);
  }
}

/* Weekly review's "Quiet projects": active projects with no session in 30+
   days and no commitment of their own, tidied up in bulk. Hidden when none. */
export function QuietProjects() {
  const projects = useAllProjects();
  const commitments = useCommitments();
  const invalidate = useInvalidate();
  const toast = useToast();
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);

  const rows = useMemo(
    () => (projects.data && commitments.data ? quietProjects(projects.data, committedProjectIds(commitments.data)) : []),
    [projects.data, commitments.data],
  );
  if (!rows.length) return null;

  const selected = rows.filter((row) => picked.has(row.id));
  const all = selected.length === rows.length;

  const toggle = (id: number) =>
    setPicked((current) => {
      const next = new Set(current);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const apply = async (action: Action) => {
    const targets = selected;
    if (!targets.length || busy) return;
    setBusy(true);
    const failed: { name: string; reason: string }[] = [];
    for (const project of targets) {
      try {
        await setStatus(project, action.status);
      } catch (error) {
        failed.push({ name: project.name, reason: errorMessage(error) });
      }
    }
    setBusy(false);
    setPicked(new Set());
    invalidate("projects", "commitments");
    const done = targets.length - failed.length;
    if (!failed.length) {
      toast.success(`${action.done} ${done} project${plural(done)}.`);
    } else {
      const names = failed.map((item) => item.name).join(", ");
      const message = `${action.done} ${done} of ${targets.length}; ${failed.length} failed: ${names}`;
      toast.error(done || failed.length > 1 ? message : `${message} (${failed[0]?.reason})`);
    }
  };

  return (
    <section className="slab nx-quiet" aria-labelledby="quiet-title">
      <div className="slab-pad nx-quiet-head">
        <h2 className="nx-title" id="quiet-title">Quiet projects</h2>
        <p className="nx-quiet-lede">
          {rows.length} active project{plural(rows.length)} {rows.length === 1 ? "hasn't" : "haven't"} had a session in {QUIET_AFTER_DAYS}+ days.
          Close out what's finished; pause what's waiting.
        </p>
      </div>
      <div className="nx-quiet-bar">
        <div className="nx-quiet-actions">
          <label className="nx-quiet-all">
            <input
              type="checkbox"
              checked={all}
              disabled={busy}
              onChange={() => setPicked(all ? new Set() : new Set(rows.map((row) => row.id)))}
            />
            <span>Select all</span>
          </label>
          {ACTIONS.map((action) => (
            <button
              key={action.status}
              type="button"
              className="btn btn--ghost"
              disabled={busy || !selected.length}
              onClick={() => void apply(action)}
            >
              {action.label}
            </button>
          ))}
        </div>
      </div>
      <div className="band-list" aria-busy={busy}>
        {rows.map((project) => {
          const idle = daysIdle(project);
          return (
            <label className="band nx-quiet-row" key={project.id}>
              <input
                type="checkbox"
                checked={picked.has(project.id)}
                disabled={busy}
                onChange={() => toggle(project.id)}
                aria-label={`Select ${project.name}`}
              />
              <div className="nx-quiet-main">
                <AppLink className="nx-review-project text-red" href={urls.updateProject(project.id)} onClick={(event) => event.stopPropagation()}>
                  {project.name}
                </AppLink>
                <small className="nx-quiet-meta">
                  {project.context ? <span className="context-chip">{project.context.name}</span> : null}
                  <span className="text-cyan">
                    {project.last_activity ? `quiet ${idle} days · last worked ${formatShortDate(project.last_activity)}` : `no sessions · started ${formatShortDate(project.start_date)}`}
                  </span>
                </small>
              </div>
              <strong className="mono text-green nx-quiet-total">{formatJournalDuration(project.total_minutes)}</strong>
            </label>
          );
        })}
      </div>
    </section>
  );
}
