import { faPlay } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { AppLink, urls } from "@/app/links";
import { formatJournalDuration, formatShortDate, parseDateish } from "@/lib/format";
import type { Project } from "@/api/types";
import { useStartProjectTimer } from "./ProjectBand";
import { useHue } from "@/lib/hue";
import { daysIdle } from "./logic";

/** "Mar – Jun 2022", "Jun 2022", "Nov 2025 – Feb 2026". */
export function monthSpan(start: string, end: string | null): string {
  const from = parseDateish(start);
  const to = parseDateish(end ?? start);
  if (!from || !to) return "";
  const month = (date: Date) => date.toLocaleDateString("en-GB", { month: "short" }).replace("Sept", "Sep");
  if (from.getFullYear() === to.getFullYear()) {
    return from.getMonth() === to.getMonth()
      ? `${month(to)} ${to.getFullYear()}`
      : `${month(from)} – ${month(to)} ${to.getFullYear()}`;
  }
  return `${month(from)} ${from.getFullYear()} – ${month(to)} ${to.getFullYear()}`;
}

/* The compact one-line project used for everything that isn't in play right
   now: quiet, paused and past projects. Name and context on the left, total
   and "when" on the right. Quiet and paused rows keep a small Start button so
   picking one back up is still one tap. */
export function ProjectRow({ project, variant }: { project: Project; variant: "quiet" | "paused" | "past" }) {
  const { start, pending } = useStartProjectTimer();
  const hue = useHue();
  const when =
    variant === "quiet"
      ? `${daysIdle(project)} days quiet`
      : variant === "paused"
        ? project.last_activity
          ? `last ${formatShortDate(project.last_activity)}`
          : "never started"
        : monthSpan(project.start_date, project.last_activity);

  return (
    <li className={`band project-row ${hue(project.id)}`} id={`project-${project.id}`}>
      <div className="project-row-main">
        <AppLink className="project-row-name" href={urls.updateProject(project.id)}>
          {project.name}
        </AppLink>
        <span className="project-row-sub">
          {project.status === "archived" ? <span className="project-row-flag">Archived</span> : null}
          {project.context ? <span className="project-row-context">{project.context.name}</span> : null}
        </span>
      </div>
      <div className="project-row-figs">
        <span className="project-row-total">{formatJournalDuration(project.total_minutes)}</span>
        <span className="project-row-when">{when}</span>
      </div>
      {variant !== "past" ? (
        <button
          className="project-row-start"
          type="button"
          title={`Start a timer on ${project.name}`}
          onClick={() => start(project)}
          disabled={pending}
        >
          <Icon icon={faPlay} />
          <span className="sr-only">Start a timer on {project.name}</span>
        </button>
      ) : null}
    </li>
  );
}
