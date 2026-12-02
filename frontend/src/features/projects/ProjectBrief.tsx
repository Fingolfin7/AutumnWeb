import { faPlay } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { AppLink, urls } from "@/app/links";
import type { ProjectDetail, Subproject } from "@/api/types";
import { useTimers } from "@/features/timers/api";
import { useStartProjectTimer } from "./ProjectBand";

/** Subprojects offered as one-tap starts before "more". */
const QUICK_STARTS = 6;

/* Open subprojects, most recently worked on first; never-worked ones last. */
export function startableSubprojects(subprojects: Subproject[]): Subproject[] {
  return subprojects
    .filter((sub) => !sub.completed_at)
    .sort((a, b) => (b.last_activity ?? "").localeCompare(a.last_activity ?? "") || a.name.localeCompare(b.name));
}

/* The top of a project's page: what the project is for, and the way back into
   it. The description reads as a brief (the journal's reading face), and the
   project and its open subprojects each start a timer in one tap. */
export function ProjectBrief({ project, onEdit }: { project: ProjectDetail; onEdit: () => void }) {
  const { start, pending } = useStartProjectTimer();
  const running = (useTimers().data ?? []).some((timer) => timer.project.id === project.id);
  const subs = startableSubprojects(project.subprojects);
  const quick = subs.slice(0, QUICK_STARTS);
  const description = project.description.trim();

  return (
    <section className="slab project-brief" aria-label="Project brief">
      <div className="project-brief-text">
        {description ? (
          <div className="project-brief-body">{description}</div>
        ) : (
          <p className="project-brief-empty">
            No brief yet.{" "}
            <button type="button" className="quiet-link" onClick={onEdit}>
              Write one
            </button>{" "}
            — what this project is for, and what done looks like.
          </p>
        )}
        {project.tags.length ? (
          <div className="project-meta">
            {project.tags.map((tag) => (
              <AppLink key={tag.id} className="tag-chip" href={urls.updateTag(tag.id)}>
                {tag.name}
              </AppLink>
            ))}
          </div>
        ) : null}
      </div>

      <div className="project-brief-start">
        <button className="btn btn--primary project-brief-go" type="button" disabled={pending} onClick={() => start(project)}>
          <Icon icon={faPlay} /> {running ? "Start another" : "Start"}
        </button>
        {quick.length ? (
          <ul className="project-brief-subs" aria-label="Start on a subproject">
            {quick.map((sub) => (
              <li key={sub.id}>
                <button
                  type="button"
                  className="sub-start"
                  disabled={pending}
                  title={`Start ${project.name} · ${sub.name}`}
                  onClick={() => start(project, [sub])}
                >
                  <Icon icon={faPlay} className="sub-start-icon" />
                  <span>{sub.name}</span>
                </button>
              </li>
            ))}
            {subs.length > quick.length ? (
              <li>
                <AppLink className="sub-start sub-start--more" href={`${urls.startTimer()}?project_id=${project.id}`}>
                  +{subs.length - quick.length} more
                </AppLink>
              </li>
            ) : null}
          </ul>
        ) : null}
      </div>
    </section>
  );
}
