import { useId, useState, type ReactNode } from "react";
import { useQuery, keepPreviousData, queryOptions, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { faChevronLeft, faChevronRight } from "@fortawesome/free-solid-svg-icons";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { AppLink, urls } from "@/app/links";
import { bootstrap } from "@/bootstrap";
import { Icon } from "@/components/Icon";
import { MarkdownActions } from "@/components/MarkdownActions";
import { SessionNote } from "@/components/SessionNote";
import { ErrorState, Skeleton } from "@/components/states";
import { addDays, formatDateKey, formatInstant, todayKey } from "@/features/notifications/dates";
import { fetchAllSessionPages, mergeSessionPages, type SessionRow } from "@/features/sessions/api";
import { formatJournalDuration } from "@/lib/format";
import { useHue } from "@/lib/hue";
import { DayRing } from "@/features/rings/DayRing";
import { useRings } from "@/features/rings/rings";
import { sessionsByProject, weeklyReviewMarkdown } from "@/lib/journalMarkdown";
import { QuietProjects } from "./QuietProjects";
import { describeMetricWeek, type WeekMetric } from "./metrics";
import { canGoNext, defaultStart, nextStart, selectedStart, sessionsLink, shiftWeek, weekParamFor } from "./weeks";
import "./review.css";

const plural = (count: number) => (count === 1 ? "" : "s");
type Week = components["schemas"]["WeeklyReview"];
type WeekProject = Week["per_project"][number];

const weekHref = (start: string, latest: string) => {
  const param = weekParamFor(start, latest);
  return param ? `${urls.weeklyReview()}?week=${param}` : urls.weeklyReview();
};

/* Weekly review (templates/core/weekly_review.html): seven days at a time,
   by default the seven ending yesterday. The window's first day is kept in
   the URL so a week can be bookmarked and Back steps through the weeks. */
export default function WeeklyReviewPage() {
  const [params] = useSearchParams();
  const timezone = bootstrap().profile.timezone;
  const latest = defaultStart(todayKey(timezone));
  const requested = selectedStart(params.get("week"));
  const start = requested && requested < latest ? requested : latest;

  const review = useQuery({
    queryKey: keys.reports("weekly-review", { week: start }),
    queryFn: () => unwrap(api.GET("/api/v2/reports/weekly-review/", { params: { query: { week: start } } })),
    placeholderData: keepPreviousData,
  });
  const data = review.data;
  const stale = review.isPlaceholderData;
  const previous = shiftWeek(start, -1);
  const next = nextStart(start, latest);
  const forward = canGoNext(start, latest);

  return (
    <>
      <header className="desk-head">
        <div>
          <h1 className="page-title">{start === latest ? "The last 7 days" : "Weekly review"}</h1>
          <p className="nx-lede">
            {formatDateKey(start)} to {formatDateKey(addDays(start, 6), true)}
          </p>
        </div>
        <nav className="nx-week-nav" aria-label="Choose a week">
          {start !== latest ? (
            <AppLink className="btn btn--quiet" href={urls.weeklyReview()}>
              Last 7 days
            </AppLink>
          ) : null}
          <AppLink className="btn" href={weekHref(previous, latest)}>
            <Icon icon={faChevronLeft} /> Previous week
          </AppLink>
          {forward ? (
            <AppLink className="btn" href={weekHref(next, latest)}>
              Next week <Icon icon={faChevronRight} />
            </AppLink>
          ) : (
            <span className="btn" aria-disabled="true">
              Next week <Icon icon={faChevronRight} />
            </span>
          )}
        </nav>
      </header>
      <WeekRings start={start} />

      {review.isPending ? (
        <section aria-busy="true">
          <Skeleton lines={4} height="1.6rem" />
        </section>
      ) : review.isError && !data ? (
        <ErrorState error={review.error} onRetry={() => void review.refetch()} />
      ) : data ? (
        <div className={stale ? "nx-review-dim" : undefined} aria-busy={stale}>
          {review.isError ? <ErrorState error={review.error} onRetry={() => void review.refetch()} /> : null}
          <dl className="figures nx-review-figures">
            <div>
              <dt>Tracked</dt>
              <dd>{data.duration_label}</dd>
            </div>
            <div>
              <dt>Session{plural(data.session_count)}</dt>
              <dd>{data.session_count}</dd>
            </div>
            <div>
              <dt>Project{plural(data.project_count)}</dt>
              <dd>{data.project_count}</dd>
            </div>
            {data.eligible_count ? (
              <div>
                <dt>Commitments met</dt>
                <dd>
                  {data.met_count} of {data.eligible_count}
                </dd>
              </div>
            ) : null}
          </dl>

          <div className="nx-review-grid">
            <WeekProjects key={data.week_start} week={data} stale={stale} />

            <section className="slab" aria-labelledby="commitments-title">
              <div className="slab-pad nx-section-head">
                <h2 className="nx-title" id="commitments-title">
                  Commitments
                </h2>
              </div>
              {data.details.length ? (
                <div className="band-list">
                  {data.details.map((item) => (
                    <article className="band nx-review-row" key={item.commitment_id}>
                      <div>
                        <AppLink className="nx-review-project" href={urls.updateCommitment(item.commitment_id)}>
                          {item.target_name}
                        </AppLink>
                        <small className="muted">
                          {item.met_period_count} of {item.period_count} period{plural(item.period_count)} met
                        </small>
                      </div>
                      {item.met ? (
                        <span className="nx-status nx-status--met">Met</span>
                      ) : (
                        <span className="nx-status nx-status--open">Needs attention</span>
                      )}
                    </article>
                  ))}
                </div>
              ) : (
                <p className="empty slab-pad">No commitment periods closed in this week.</p>
              )}
              <div className="slab-foot">
                <AppLink className="btn btn--ghost" href={urls.home()}>
                  See commitments
                </AppLink>
              </div>
            </section>
          </div>
          {data.metrics.length ? <MetricProgress metrics={data.metrics} /> : null}
          {start === latest ? <QuietProjects /> : null}
        </div>
      ) : null}
    </>
  );
}

/* The week at a glance: a ring a day, each opening that day in the journal. */
function WeekRings({ start }: { start: string }) {
  const rings = useRings(start, addDays(start, 6));
  return (
    <ol className="week-rings">
      {rings.map((ring) => {
        const minutes = ring.arcs.reduce((sum, arc) => sum + arc.to - arc.from, 0);
        return (
          <li key={ring.day}>
            <AppLink href={sessionsLink(ring.day, ring.day)}>
              <DayRing date={ring.day} arcs={ring.arcs} />
              <span>{new Date(`${ring.day}T12:00:00`).toLocaleDateString(undefined, { weekday: "short" })}</span>
              <b>{minutes ? formatJournalDuration(minutes) : "Off"}</b>
            </AppLink>
          </li>
        );
      })}
    </ol>
  );
}

/* Each tracked number's week next to its usual week and its time. */
function MetricProgress({ metrics }: { metrics: WeekMetric[] }) {
  return (
    <section className="slab nx-quiet" aria-labelledby="metrics-title">
      <div className="slab-pad nx-section-head">
        <h2 className="nx-title" id="metrics-title">
          Tracked numbers
        </h2>
      </div>
      <ul className="metric-week-list">
        {metrics.map((row) => {
          const words = describeMetricWeek(row);
          return (
            <li className="metric-week-row" key={row.project.id}>
              <span>
                <AppLink className="nx-review-project" href={urls.updateProject(row.project.id)}>
                  {row.project.name}
                </AppLink>{" "}
                <span className="muted">{row.metric}</span>
              </span>
              <strong className="mono">{words.change}</strong>
              <span className="metric-week-sub">
                <span>{[words.usual, words.standing].filter(Boolean).join(", ")}</span>
                <span>
                  {formatJournalDuration(row.minutes)} tracked, usually {formatJournalDuration(row.usual_minutes)}
                </span>
                {words.pace ? <span className={words.pace.onPace ? undefined : "plan-tone--late"}>{words.pace.label}</span> : null}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function weekSessions(week: Week) {
  return queryOptions({
    queryKey: keys.reports("weekly-review-sessions", { start: week.window_start, end: week.window_end }),
    staleTime: 60_000,
    networkMode: "always",
    queryFn: async ({ signal }) => {
      // Pad the calendar-date filter, then use the report's exact instants.
      // Midnight transitions can shift the report's local-day boundaries.
      const pages = await fetchAllSessionPages({
        start_date: addDays(week.week_start, -1),
        end_date: addDays(week.week_end, 1),
      }, { signal, includeHtml: true });
      const start = Date.parse(week.window_start);
      const end = Date.parse(week.window_end);
      return mergeSessionPages(pages).filter((session) => {
        const instant = Date.parse(session.end ?? "");
        return instant >= start && instant < end;
      });
    },
  });
}

function WeekProjects({ week, stale }: { week: Week; stale: boolean }) {
  const [requested, setRequested] = useState(false);
  const queryClient = useQueryClient();
  const options = weekSessions(week);
  const sessions = useQuery({ ...options, enabled: requested && !stale });
  const grouped = sessions.data ? sessionsByProject(sessions.data) : null;

  return (
    <section className="slab" aria-labelledby="projects-title">
      <div className="slab-pad nx-section-head nx-week-project-head">
        <h2 className="nx-title" id="projects-title">Projects</h2>
        {week.session_count ? (
          <MarkdownActions
            copyLabel="Copy week as Markdown"
            filename={`autumn-week-${week.week_start}.md`}
            load={async () => weeklyReviewMarkdown(week, await queryClient.fetchQuery(options))}
            disabled={stale}
            showDownload
          />
        ) : null}
      </div>
      {week.per_project.length ? (
        <div className="band-list">
          {week.per_project.map((project) => (
            <ProjectNotes
              key={project.project_id}
              project={project}
              share={project.total_minutes / Math.max(...week.per_project.map((row) => row.total_minutes), 1)}
              timeZone={week.timezone}
              sessions={grouped ? grouped.get(project.project_id) ?? [] : null}
              error={sessions.error}
              retry={() => void sessions.refetch()}
              request={() => setRequested(true)}
            />
          ))}
        </div>
      ) : (
        <p className="empty slab-pad">No completed sessions in this week.</p>
      )}
      <div className="slab-foot">
        <AppLink className="btn btn--ghost" href={sessionsLink(week.week_start, week.week_end)}>Browse sessions</AppLink>
      </div>
    </section>
  );
}

function ProjectNotes({ project, share, timeZone, sessions, error, retry, request }: {
  project: WeekProject;
  /** Of the week's biggest project, 0 to 1. */
  share: number;
  timeZone: string;
  sessions: SessionRow[] | null;
  error: Error | null;
  retry: () => void;
  request: () => void;
}) {
  const id = useId();
  const hue = useHue();
  const [open, setOpen] = useState(false);
  let notes: ReactNode = null;
  if (open) {
    if (!sessions) {
      notes = error ? <ErrorState error={error} onRetry={retry} /> : <div aria-busy="true" role="status">Loading session notes…</div>;
    } else if (sessions.length) {
      notes = (
        <ul className="nx-review-notes-list">
          {sessions.map((session) => (
            <li className="journal-entry" key={session.id}>
              <div className="nx-review-note-heading">
                <AppLink href={urls.updateSession(session.id)}>{formatInstant(session.end, timeZone)}</AppLink>
                <span className="muted mono">{formatJournalDuration(session.duration_minutes)}</span>
              </div>
              <SessionNote id={`${id}-${session.id}`} html={session.note_html} text={session.note} />
            </li>
          ))}
        </ul>
      );
    } else {
      notes = <p className="muted">No completed sessions for this project in this week.</p>;
    }
  }
  return (
    <article className={`band week-project ${hue(project.project_id)}`}>
      <div className="nx-review-row">
        <div>
          <AppLink className="nx-review-project" href={urls.updateProject(project.project_id)}>{project.project_name}</AppLink>
          <small className="muted">{project.session_count} session{plural(project.session_count)}</small>
        </div>
        <div className="nx-review-actions">
          <strong className="mono">{formatJournalDuration(project.total_minutes)}</strong>
          <AppLink className="btn btn--quiet" href={`${urls.startTimer()}?project_id=${project.project_id}`}>
            Start timer
          </AppLink>
        </div>
      </div>
      <div className="week-project-bar" aria-hidden="true">
        <span style={{ width: `${share * 100}%` }} />
      </div>
      <details className="nx-review-notes" onToggle={(event) => {
        const expanded = event.currentTarget.open;
        setOpen(expanded);
        if (expanded) request();
      }}>
        <summary className="quiet-link">Session notes</summary>
        {notes}
      </details>
    </article>
  );
}
