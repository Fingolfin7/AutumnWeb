import { faExclamationCircle, faPlay, faPlus } from "@fortawesome/free-solid-svg-icons";
import { DiscardPending } from "@/components/DiscardPending";
import { Icon } from "@/components/Icon";
import { AppLink, urls } from "@/app/links";
import { useToast } from "@/app/toasts";
import { errorMessage } from "@/api/errors";
import { formatDate, formatJournalDuration, formatShortDate } from "@/lib/format";
import { useHue } from "@/lib/hue";
import { useStartTimer } from "@/features/timers/api";
import type { Commitment, Project } from "@/api/types";
import { Rhythm } from "./RhythmBars";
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
        onSuccess: () => toast.success(`Started ${[project.name, ...subprojects.map((s) => s.name)].join(", ")}.`),
        onError: (error) => toast.error(`Couldn't start the timer: ${errorMessage(error)}`),
      },
    );
  return { start, pending: mutation.isPending };
}

/* An active project as a tile in its own colour, the colour the "now" column
   turns when its timer starts. Along the foot, half a year of weeks. */
export function ProjectBand({
  project,
  running,
  commitment,
  weeks,
}: {
  project: Project;
  running: boolean;
  /** The project's own active commitment, for the progress meter. */
  commitment?: Commitment;
  weeks?: number[];
}) {
  const { start, pending } = useStartProjectTimer();
  const hue = useHue();
  const period = commitment?.current_period;
  const share = Math.round(period?.percentage ?? 0);
  const thisWeek = weeks?.at(-1) ?? 0;

  return (
    <li className={`tile ${hue(project.id)}`} id={`project-${project.id}`}>
      <div className="tile-head">
        <div className="tile-title">
          {project.pending_sync ? (
            /* Created offline: usable, but no page to edit it until it syncs. */
            <span className="project-name">{project.name}</span>
          ) : (
            <AppLink className="project-name" href={urls.updateProject(project.id)}>
              {project.name}
            </AppLink>
          )}
          <p className="tile-meta">
            {project.context ? <AppLink href={urls.updateContext(project.context.id)}>{project.context.name}</AppLink> : null}
            {project.tags.map((tag) => (
              <AppLink key={tag.id} href={urls.updateTag(tag.id)}>
                {tag.name}
              </AppLink>
            ))}
          </p>
        </div>
        <button
          className="tile-start"
          type="button"
          title={running ? `Start another timer on ${project.name}; one is already running` : `Start a timer on ${project.name}`}
          onClick={() => start(project)}
          disabled={pending}
        >
          <Icon icon={faPlay} />
          <span className="sr-only">{running ? `Start another timer on ${project.name}, one is already running` : `Start a timer on ${project.name}`}</span>
        </button>
      </div>

      {project.pending_sync ? (
        <>
          <p className="tile-line">Saved offline, waiting to sync</p>
          <div className="action-row">
            <AppLink className="btn btn--quiet" href={urls.createSubproject(project.id)}>
              <Icon icon={faPlus} /> Subproject
            </AppLink>
            <DiscardPending id={project.id} name={project.name} />
          </div>
        </>
      ) : (
        <>
          <p className="tile-total" title={`${formatDate(project.start_date)} to ${formatDate(project.last_activity)}`}>
            <b>{formatJournalDuration(project.total_minutes)}</b>
            {running ? (
              <AppLink href={urls.timers()}>
                <span className="live-dot" /> Running now
              </AppLink>
            ) : (
              <span>{thisWeek ? `${formatJournalDuration(thisWeek * 60)} this week` : `last ${formatShortDate(project.last_activity ?? project.start_date)}`}</span>
            )}
          </p>
          <PlanLine project={project} />
        </>
      )}
      {period ? (
        <div className="tile-commit">
          <span>{commitment.period ? `${commitment.period[0]!.toUpperCase()}${commitment.period.slice(1)} commitment` : "Commitment"}</span>
          <span>{share}%</span>
          <div className="meter">
            <div className="meter-fill" style={{ width: `${Math.min(100, share)}%` }} />
          </div>
        </div>
      ) : null}
      <Rhythm weeks={weeks} name={project.name} />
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
    const target = metric.target_value !== null ? ` of ${withUnit(metric.target_value, metric.unit)}` : "";
    parts.push({ key: "metric", text: target ? `${current}${target}` : withUnit(current, metric.unit) });
  }
  if (!parts.length) return null;
  const line = parts.map((part) => part.text).join(", ");
  return (
    <p className="tile-line">
      {parts.some((part) => part.tone === "late") ? <Icon icon={faExclamationCircle} /> : null} {line[0]!.toUpperCase() + line.slice(1)}
    </p>
  );
}
