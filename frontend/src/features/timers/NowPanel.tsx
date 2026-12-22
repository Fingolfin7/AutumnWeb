import { Fragment, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { faHistory, faPlay, faRedo, faStop, faTrash } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { ConfirmDialog } from "@/components/Sheet";
import { AppLink, urls } from "@/app/links";
import { useActiveContext } from "@/app/context";
import { useToast } from "@/app/toasts";
import { errorMessage } from "@/api/errors";
import type { Timer } from "@/api/types";
import { dashboardQuery } from "@/features/dashboard/api";
import { Dial } from "@/features/rings/Dial";
import { elapsedSeconds, formatClock, formatJournalDuration, formatTime, parseInstant } from "@/lib/format";
import { useHue } from "@/lib/hue";
import { TimerNoteEditor } from "./TimerNoteEditor";
import { TimerReminders } from "./TimerReminders";
import { useDeleteTimer, useNow, useOutsideContextTimerCount, useRestartTimer, useStartTimer, useTimers } from "./api";

/* Which of several running timers the column shows. The latest started one
   unless another was picked. */
let picked: number | null = null;
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
export function featureTimer(id: number) {
  picked = id;
  listeners.forEach((listener) => listener());
}
export function useFeaturedTimer(): { featured: Timer | null; others: Timer[]; loading: boolean } {
  const { data, isPending } = useTimers();
  const chosen = useSyncExternalStore(subscribe, () => picked);
  const running = data ?? [];
  const latest = running.reduce<Timer | null>((best, timer) => (!best || Date.parse(timer.start) > Date.parse(best.start) ? timer : best), null);
  const featured = running.find((timer) => timer.id === chosen) ?? latest;
  return { featured, others: running.filter((timer) => timer !== featured), loading: isPending };
}

/** "42:07" or "1:05:12", ticking. */
export function Clock({ start }: { start: string }) {
  const seconds = elapsedSeconds(start, useNow());
  const clock = formatClock(seconds);
  return <>{seconds < 3600 ? clock.slice(3) : clock.replace(/^0/, "")}</>;
}

/* The colour behind the column. A new timer's colour spreads from the start
   button over the last one; a page that opens on a running timer just has it. */
export function Flood({ hue }: { hue: string }) {
  const history = useRef({ now: hue, before: hue, opened: true });
  if (history.current.now !== hue) history.current = { now: hue, before: history.current.now, opened: false };
  const { before, opened } = history.current;
  return (
    <div className="flood" aria-hidden="true">
      <div className={`flood-layer ${before}`} />
      <div key={hue} className={`flood-layer ${hue}${opened ? "" : " flood-layer--spread"}`} />
    </div>
  );
}

export const timerState = (timer: Timer) => (timer.pending_sync ? "Running, saved offline" : timer.id < 0 ? "Starting…" : "Running");

/* The "now" column on the desk, the top of Today on a phone, and the phone's
   whole Timers page. `note` brings the note editor and reminders; `card`
   false leaves out the article, for the desk's Timers page, which has its own. */
export function NowPanel({ note = false, card = true, children }: { note?: boolean; card?: boolean; children?: ReactNode }) {
  const { featured, others } = useFeaturedTimer();
  const hueOf = useHue();
  const live = [featured, ...others].flatMap((timer) => (timer ? [{ start: timer.start, hue: hueOf(timer.project.id) }] : []));
  const Card = card ? "article" : "div";

  return (
    <div className="now">
      {featured ? (
        <Card className="now-card" {...(card ? { "aria-label": `Running timer: ${featured.project.name}` } : {})}>
          <Dial live={live}>
            <p className="now-state">{timerState(featured)}</p>
            <p className="now-clock">
              <Clock start={featured.start} />
            </p>
            <p className="now-since">since {formatTime(featured.start, false)}</p>
          </Dial>
          <TimerName timer={featured} />
          <AutoStop timer={featured} />
          {note ? (
            <>
              <TimerReminders timer={featured} />
              <TimerNoteEditor key={featured.uuid ?? featured.id} timer={featured} />
            </>
          ) : null}
          {card && !note ? <NoteLink timer={featured} /> : null}
          <TimerActions timer={featured} />
        </Card>
      ) : (
        <Idle live={live} />
      )}
      {others.length ? (
        <ul className="now-others" aria-label="Also running">
          {others.map((timer) => (
            <li key={timer.id}>
              <button type="button" className={`now-other ${hueOf(timer.project.id)}`} onClick={() => featureTimer(timer.id)} title={`Show ${timer.project.name}`}>
                <span className="swatch" />
                <span className="now-other-name">{timer.project.name}</span>
                <span className="now-other-clock">
                  <Clock start={timer.start} />
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <OutsideContextNotice />
      {featured ? (
        <p className="now-more">
          <AppLink href={urls.startTimer()}>Start another</AppLink>
          <AppLink href={urls.logSession()}>Log past session</AppLink>
        </p>
      ) : null}
      {children}
    </div>
  );
}

export function TimerName({ timer }: { timer: Timer }) {
  return (
    <>
      <h2 className="now-project">
        {/* A project created offline has no page until it syncs. */}
        {timer.project.id > 0 ? <AppLink href={urls.updateProject(timer.project.id)}>{timer.project.name}</AppLink> : timer.project.name}
      </h2>
      {timer.subproject_allocations.length ? (
        <p className="now-subs">
          {timer.subproject_allocations.map((sub, index) => (
            <Fragment key={sub.subproject_id}>
              {index ? ", " : null}
              {sub.subproject_id > 0 ? <AppLink href={urls.updateSubproject(sub.subproject_id)}>{sub.name}</AppLink> : sub.name}
            </Fragment>
          ))}
        </p>
      ) : null}
    </>
  );
}

export function AutoStop({ timer }: { timer: Timer }) {
  const now = useNow();
  const stopAt = parseInstant(timer.auto_stop_at);
  const start = parseInstant(timer.start);
  if (!stopAt || !start || stopAt <= start) return null;
  const left = Math.max(0, Math.floor((stopAt.getTime() - now) / 1000));
  const done = Math.max(0, Math.min(100, ((now - start.getTime()) / (stopAt.getTime() - start.getTime())) * 100));
  return (
    <div className="now-autostop">
      <div className="now-autostop-bar">
        <div style={{ width: `${done.toFixed(1)}%` }} />
      </div>
      <p>Stops by itself in {formatClock(left)}</p>
    </div>
  );
}

/* Phones write the note on the Timers page; Today links there. */
function NoteLink({ timer }: { timer: Timer }) {
  const text = timer.note?.trim();
  return (
    <AppLink className="now-note-link" href={`${urls.timers()}#timer-note-${timer.id}`}>
      {text ? <span className="now-note-peek">{text.slice(-160)}</span> : null}
      <span>{text ? "Continue the note" : "Add a note"}</span>
    </AppLink>
  );
}

export function TimerActions({ timer }: { timer: Timer }) {
  const toast = useToast();
  const navigate = useNavigate();
  const restart = useRestartTimer();
  const remove = useDeleteTimer();
  const [confirmRemove, setConfirmRemove] = useState(false);
  /* In flight to the server; a queued offline timer is settled locally. */
  const pending = timer.id < 0 && !timer.pending_sync;
  return (
    <div className="now-actions">
      <AppLink
        className="btn btn--stop btn--lg"
        href={urls.stopTimer(timer.id)}
        onClick={(event) => {
          if (pending) return event.preventDefault();
          if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          navigate(urls.stopTimer(timer.id), { state: { stopRequestedAt: Date.now() } });
        }}
      >
        <Icon icon={faStop} /> Stop
      </AppLink>
      <button
        className="btn-icon"
        type="button"
        title="Restart this timer from zero"
        disabled={pending || timer.pending_sync || restart.isPending}
        onClick={() =>
          restart
            .mutateAsync(timer)
            .then(() => toast.success("Restarted timer"))
            .catch((error) => toast.error(`Couldn't restart: ${errorMessage(error)}`))
        }
      >
        <Icon icon={faRedo} />
        <span className="sr-only">Restart timer</span>
      </button>
      <button className="btn-icon" type="button" title="Remove without saving" disabled={pending} onClick={() => setConfirmRemove(true)}>
        <Icon icon={faTrash} />
        <span className="sr-only">Remove timer</span>
      </button>
      <ConfirmDialog
        open={confirmRemove}
        title="Remove this timer?"
        body={<>The running {timer.project.name} timer is discarded without saving a session.</>}
        confirmLabel="Remove"
        danger
        busy={remove.isPending}
        onClose={() => setConfirmRemove(false)}
        onConfirm={() => {
          setConfirmRemove(false);
          /* mutateAsync, not mutate(..., callbacks): the panel unmounts as soon
             as the optimistic update removes the timer, and per-call callbacks
             are dropped for unmounted observers. */
          remove
            .mutateAsync(timer)
            .then(() => toast.success("Removed timer"))
            .catch((error) => toast.error(`Couldn't remove: ${errorMessage(error)}`));
        }}
      />
    </div>
  );
}

function Idle({ live }: { live: { start: string; hue: string }[] }) {
  const { contextIdsParam } = useActiveContext();
  const dashboard = useQuery({ ...dashboardQuery(contextIdsParam), staleTime: 5 * 60_000 });
  const start = useStartTimer();
  const toast = useToast();
  const hueOf = useHue();
  const quick = dashboard.data?.quick_starts ?? [];
  const today = dashboard.data?.today_total ?? 0;
  return (
    <section className="now-card" aria-label="Start a new timer">
      <Dial live={live}>
        {today ? <p className="now-clock">{formatJournalDuration(today)}</p> : <p className="now-quiet">Nothing yet today</p>}
        {today ? <p className="now-since">tracked today</p> : null}
      </Dial>
      <div className="now-actions">
        <AppLink className="btn btn--primary btn--lg" href={urls.startTimer()}>
          <Icon icon={faPlay} /> New timer
        </AppLink>
        <AppLink className="btn-icon" href={urls.logSession()} title="Log past session">
          <Icon icon={faHistory} />
          <span className="sr-only">Log past session</span>
        </AppLink>
      </div>
      {quick.length ? (
        <>
          <h2 className="now-quick-title">Pick up again</h2>
          <ul className="now-quick">
            {quick.map((item) => (
              <li key={item.label}>
                <button
                  type="button"
                  className={`now-quick-start ${hueOf(item.project.id)}`}
                  disabled={start.isPending}
                  onClick={() =>
                    start.mutate(
                      {
                        project_id: item.project.id,
                        subproject_ids: item.subprojects.map((sub) => sub.id),
                        optimistic: { projectName: item.project.name, subprojects: item.subprojects },
                      },
                      {
                        onSuccess: () => toast.success(`Started ${item.project.name}.`),
                        onError: (error) => toast.error(`Couldn't start the timer: ${errorMessage(error)}`),
                      },
                    )
                  }
                >
                  <span className="swatch" />
                  <span>
                    {item.project.name}
                    {item.subprojects.length ? <small>{item.subprojects.map((sub) => sub.name).join(", ")}</small> : null}
                  </span>
                  <Icon icon={faPlay} />
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}

/* The context switch hides timers running elsewhere (started from another
   context's project, the CLI or MCP); say so rather than lose them. */
function OutsideContextNotice() {
  const count = useOutsideContextTimerCount();
  const { setContextId } = useActiveContext();
  if (!count) return null;
  return (
    <p className="now-outside">
      <span>{count === 1 ? "1 timer running in other contexts" : `${count} timers running in other contexts`}</span>{" "}
      <button type="button" onClick={() => void setContextId(null)}>
        Show all
      </button>
    </p>
  );
}

/* The installed app's status bar takes the column's colour. */
export function useStatusBar(selector: string, ...when: unknown[]) {
  useEffect(() => {
    const node = document.querySelector(selector);
    const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
    if (node && meta) meta.content = getComputedStyle(node).backgroundColor;
  }, [selector, ...when]); // eslint-disable-line react-hooks/exhaustive-deps
}
