import { faCheck, faPen, faTrash, faUndo } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { AppLink, urls } from "@/app/links";
import { useToast } from "@/app/toasts";
import { formatShortDate, formatJournalDuration, toOffsetIso } from "@/lib/format";
import type { Subproject } from "@/api/types";
import { failure, useUpdateSubproject } from "./api";
import { conflictCurrent } from "./forms";

/** Open subprojects first (as the server orders them), finished ones after, latest finished first. */
export function orderSubprojects(subprojects: Subproject[]): Subproject[] {
  const open = subprojects.filter((sub) => !sub.completed_at);
  const done = subprojects
    .filter((sub) => sub.completed_at)
    .sort((a, b) => (b.completed_at ?? "").localeCompare(a.completed_at ?? ""));
  return [...open, ...done];
}

export function subprojectSummary(subprojects: Subproject[]): string {
  const done = subprojects.filter((sub) => sub.completed_at).length;
  return done ? `${done}/${subprojects.length} done` : String(subprojects.length);
}

/* One subproject on its project's page. A subproject can be finished (a
   chapter, a milestone) and reopened; finished ones stay listed, quieter. */
export function SubprojectItem({ sub }: { sub: Subproject }) {
  const update = useUpdateSubproject(sub.id);
  const toast = useToast();
  const done = !!sub.completed_at;

  const setDone = (next: boolean) => {
    const patch = { completed_at: next ? toOffsetIso(new Date()) : null };
    update.mutate(
      { patch, version: sub.version },
      {
        onSuccess: () => toast.success(next ? `${sub.name} done.` : `${sub.name} reopened.`),
        onError: (error) => {
          const current = conflictCurrent<Subproject>(error);
          if (current) update.mutate({ patch, version: current.version });
          else toast.error(failure(next ? "mark it done" : "reopen it", error));
        },
      },
    );
  };

  return (
    <li className={`band project sub-item${done ? " is-done" : ""}`} id={`subproject-${sub.id}`}>
      <button
        type="button"
        className={`sub-check${done ? " is-done" : ""}`}
        aria-pressed={done}
        title={done ? `Reopen ${sub.name}` : `Mark ${sub.name} done`}
        disabled={update.isPending}
        onClick={() => setDone(!done)}
      >
        <Icon icon={done ? faCheck : faCheck} />
        <span className="sr-only">{done ? `Reopen ${sub.name}` : `Mark ${sub.name} done`}</span>
      </button>
      <div className="u-grow">
        <div className="project-top">
          <AppLink className="project-name text-blue" href={urls.updateSubproject(sub.id)}>
            {sub.name}
          </AppLink>
        </div>
        <p className="project-total">{formatJournalDuration(sub.total_minutes)}</p>
        <p className="project-dates">
          {done ? `Done ${formatShortDate(sub.completed_at)}` : sub.last_activity ? `last ${formatShortDate(sub.last_activity)}` : "Not started"}
        </p>
      </div>
      <div className="u-row u-gap-2">
        {done ? (
          <button type="button" className="btn-icon" title="Reopen" disabled={update.isPending} onClick={() => setDone(false)}>
            <Icon icon={faUndo} />
            <span className="sr-only">Reopen {sub.name}</span>
          </button>
        ) : null}
        <AppLink className="btn-icon" href={urls.updateSubproject(sub.id)} title="Edit subproject">
          <Icon icon={faPen} />
          <span className="sr-only">Edit {sub.name}</span>
        </AppLink>
        <AppLink className="btn-icon btn-icon--danger" href={urls.deleteSubproject(sub.id)} title="Delete subproject">
          <Icon icon={faTrash} />
          <span className="sr-only">Delete {sub.name}</span>
        </AppLink>
      </div>
    </li>
  );
}
