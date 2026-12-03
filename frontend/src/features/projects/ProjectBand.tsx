import { faPlay, faPlus } from "@fortawesome/free-solid-svg-icons";
import { DiscardPending } from "@/components/DiscardPending";
import { Icon } from "@/components/Icon";
import { AppLink, urls } from "@/app/links";
import { useToast } from "@/app/toasts";
import { errorMessage } from "@/api/errors";
import { formatDate, formatDurationWords } from "@/lib/format";
import { useStartTimer } from "@/features/timers/api";
import type { Commitment, Project } from "@/api/types";
import { budgetUsed, deadline, withUnit } from "./plan";

/* Starts a timer on a project (optionally on some of its subprojects) with
   the usual toasts. Shared by every Start button on the projects pages. */
export function useStartProjectTimer() {
  const mutation = useStartTimer();
  const toast = useToast();
  const start = (project: Pick<Project, "id" | "name">, subprojects: { id: number; name: string }[] = []) =>
    mutation.mutate(
      {
        project_id: project.id,
        ...(subprojects.length ? { subproject_ids: subprojects.map((s) => s.id) } : {}),
        optimistic: { projectName: project.name, subprojects: subprojects.map((s) => ({ id: s.id, name: s.name })) },
      },
      {
        onSuccess: () => toast.success(`Started ${[project.name, ...subprojects.map((s) => s.name)].join(" · ")}.`),
        onError: (error) => toast.error(`Couldn't start the timer: ${errorMessage(error)}`),
      },
    );
  return { start, pending: mutation.isPending };
}

/* One project row (partials/project_band.html), also used by the Related
   section. Its primary action starts a timer on the project. */
export function ProjectBand({
  project,
  running,
  commitment,
  tagColors,
}: {
  project: Project;
  running: boolean;
  /** The project's own active commitment, for the progress meter. */
  commitment?: Commitment;
  tagColors: Map<number, string | null>;
}) {
  const { start, pending } = useStartProjectTimer();
  const label = running
    ? `Start another timer on ${project.name}, one is already running`
    : `Start a timer on ${project.name}`;
  const onStart = () => start(project);

  const period = commitment?.current_period;
  return (
    <li className="band project" id={`project-${project.id}`}>
      <div className="u-grow">
        <div className="project-top">
          {project.pending_sync ? (
            /* Created offline: usable, but no page to edit it until it syncs. */
            <span className="project-name">{project.name}</span>
          ) : (
            <AppLink className="project-name" href={urls.updateProject(project.id)}>
              {project.name}
            </AppLink>
          )}
          {running ? (
            <AppLink className="project-running" href={urls.timers()} title="A timer is already running on this project">
              <span className="live-dot" /> running
            </AppLink>
          ) : null}
        </div>

        {project.context || project.tags.length ? (
          <div className="project-meta">
            {project.context ? (
              <AppLink className="context-chip" href={urls.updateContext(project.context.id)}>
                {project.context.name}
              </AppLink>
            ) : null}
            {project.tags.map((tag) => {
              const color = tagColors.get(tag.id);
              return (
                <AppLink
                  key={tag.id}
                  className="tag-chip"
                  href={urls.updateTag(tag.id)}
                  style={color ? ({ "--tag": color } as React.CSSProperties) : undefined}
                >
                  {tag.name}
                </AppLink>
              );
            })}
          </div>
        ) : null}

        {project.pending_sync ? (
          <>
            <p className="project-dates">Saved offline · waiting to sync</p>
            <div className="action-row">
              <AppLink className="btn btn--quiet" href={urls.createSubproject(project.id)}>
                <Icon icon={faPlus} /> Subproject
              </AppLink>
              <DiscardPending id={project.id} name={project.name} />
            </div>
          </>
        ) : (
          <>
            <p className="project-total">{formatDurationWords(project.total_minutes)}</p>
            <p className="project-dates">
              {formatDate(project.start_date)} &rarr; {formatDate(project.last_activity)}
            </p>
            <PlanLine project={project} />
          </>
        )}

        {period ? (
          <div className="project-commit">
            <div className="meter">
              <div className={`meter-fill ${period.status ?? ""}`} style={{ width: `${Math.round(period.percentage ?? 0)}%` }} />
            </div>
          </div>
        ) : null}
      </div>

      <button
        className={`project-start${running ? " is-running" : ""}`}
        type="button"
        title={running ? `Start ANOTHER timer on ${project.name} — one is already running` : `Start a timer on ${project.name}`}
        onClick={onStart}
        disabled={pending}
      >
        <Icon icon={faPlay} />
        <span className="sr-only">{label}</span>
      </button>
    </li>
  );
}

/* The plan at a glance on a card: due, budget and the tracked number, each
   only when set. */
function PlanLine({ project }: { project: Project }) {
  const parts: { key: string; text: string; tone?: string }[] = [];
  if (project.due_date) {
    const when = deadline(project.due_date);
    parts.push({ key: "due", text: when.days < 0 || when.label.startsWith("due") ? when.label : `due ${when.label}`, tone: when.tone });
  }
  if (project.estimate_minutes) {
    const share = budgetUsed(project.total_minutes, project.estimate_minutes);
    parts.push({ key: "budget", text: `${Math.round(share * 100)}% of budget`, tone: share > 1 ? "late" : undefined });
  }
  const metric = project.metric;
  const current = project.metric_summary?.current;
  if (metric && current !== null && current !== undefined) {
    const target = metric.target_value !== null ? ` → ${withUnit(metric.target_value, metric.unit)}` : "";
    parts.push({ key: "metric", text: `${withUnit(current, metric.unit)}${target}` });
  }
  if (!parts.length) return null;
  return (
    <p className="project-plan">
      {parts.map((part) => (
        <span key={part.key} className={`project-plan-part${part.tone ? ` plan-tone--${part.tone}` : ""}${part.key === "metric" ? " text-yellow" : ""}`}>
          {part.text}
        </span>
      ))}
    </p>
  );
}
