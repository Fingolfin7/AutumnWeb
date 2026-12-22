import { Navigate, useParams } from "react-router";
import { faExclamationTriangle, faTrash } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { Empty, ErrorState, Skeleton } from "@/components/states";
import { AppLink, urls } from "@/app/links";
import { BackLink, useFinishForm } from "@/app/PageHistory";
import { ApiError } from "@/api/errors";
import { formatJournalDate, formatJournalDuration, formatTimeRange } from "@/lib/format";
import { useHue } from "@/lib/hue";
import { SessionNote } from "@/components/SessionNote";
import { crossesDst } from "./SessionBand";
import { parseSessionParam, useDeleteSession, useSession, type SessionRow } from "./api";

/* /delete_session/<id>/ (delete_session.html): a confirm page showing the
   session about to disappear in the same shape the lists show it. Back is the
   quiet default; Delete wears the destructive colour. Unlike the old page the
   toast that follows offers Undo (the session is re-recorded with the same
   uuid, times, note and split). */
export default function DeleteSessionPage() {
  const { sessionId } = useParams();
  const query = useSession(sessionId);
  const finish = useFinishForm();
  const remove = useDeleteSession();

  if (parseSessionParam(sessionId).kind === "invalid") return <Gone />;
  if (query.isPending) return <Skeleton lines={5} height="2rem" />;
  if (query.isError) {
    return query.error instanceof ApiError && query.error.status === 404 ? (
      <Gone />
    ) : (
      <ErrorState error={query.error} onRetry={() => void query.refetch()} />
    );
  }
  const session = query.data;
  /* A running timer is discarded through the timer pages, not as a session. */
  if (session.active) return <Navigate to={`/remove_timer/${session.id}/`} replace />;

  return (
    <>
      <div className="desk-head">
        <div>
          <h1 className="page-title">Delete session?</h1>
        </div>
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          remove.mutate(session, { onSuccess: () => finish(urls.sessions()) });
        }}
      >
        <SessionSummary session={session} />

        <p className="confirm-warn">
          <Icon icon={faExclamationTriangle} /> This removes the session and its time from every total. You can undo straight after.
        </p>

        <div className="form-actions">
          <BackLink fallback={urls.sessions()} />
          <button className="btn btn--stop btn--spacer" type="submit" disabled={remove.isPending}>
            <Icon icon={faTrash} /> {remove.isPending ? "Deleting..." : "Delete session"}
          </button>
        </div>
      </form>
    </>
  );
}

function Gone() {
  return (
    <>
      <div className="desk-head">
        <h1 className="page-title">Session not found</h1>
      </div>
      <Empty>That session no longer exists. It may already have been deleted.</Empty>
      <div className="form-actions">
        <BackLink fallback={urls.sessions()} />
      </div>
    </>
  );
}

function SessionSummary({ session }: { session: SessionRow }) {
  const hue = useHue();
  return (
    <article className={`band journal-entry ${hue(session.project.id)}`}>
      <div className="journal-heading">
        <AppLink className="session-project" href={urls.updateProject(session.project.id)}>
          {session.project.name}
        </AppLink>
        <span className="journal-duration">{formatJournalDuration(session.duration_minutes)}</span>
        <div className="journal-meta">
          {session.subproject_allocations.length ? <span className="journal-subs">{session.subproject_allocations.map((sub) => sub.name).join(", ")}</span> : null}
          <span className="journal-time">{formatJournalDate(session.end ?? session.start)}</span>
          <span className="journal-time">{formatTimeRange(session.start, session.end)}</span>
          {crossesDst(session) ? <span className="badge-dst" title="Session crosses a daylight savings transition">DST</span> : null}
        </div>
      </div>
      {session.note ? <SessionNote id="note" html={session.note_html} text={session.note} /> : null}
    </article>
  );
}
