import { useEffect } from "react";
import { useLocation } from "react-router";
import { faHistory, faPlay } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { ErrorState, Skeleton } from "@/components/states";
import { AppLink, urls } from "@/app/links";
import { useWide } from "@/app/theme";
import type { Timer } from "@/api/types";
import { formatTime } from "@/lib/format";
import { useHue } from "@/lib/hue";
import { AutoStop, Clock, Flood, NowPanel, TimerActions, TimerName, timerState, useFeaturedTimer } from "./NowPanel";
import { Suggestions } from "./Suggestions";
import { TimerNoteEditor } from "./TimerNoteEditor";
import { TimerReminders } from "./TimerReminders";
import { useTimers } from "./api";

/* Timers. On a phone this is the "now" screen, filled with the running
   project's colour. On the desk the column already has the clock, so the page
   gives each running timer room to write. */
export default function TimersPage() {
  const timers = useTimers();
  const wide = useWide();
  const { hash } = useLocation();
  const { featured } = useFeaturedTimer();
  const hueOf = useHue();
  const loaded = !!timers.data;

  /* Today's "Continue the note" lands on #timer-note-<id>: focus that note. */
  useEffect(() => {
    if (loaded && hash) document.getElementById(decodeURIComponent(hash.slice(1)))?.focus();
  }, [loaded, hash]);

  if (timers.isError && !timers.data) return <ErrorState error={timers.error} onRetry={() => void timers.refetch()} />;

  if (!wide) {
    const hue = featured ? hueOf(featured.project.id) : "is-idle";
    return (
      <>
        <h1 className="sr-only">Timers</h1>
        <div className={`now-hero now-hero--full ${hue}`}>
          <Flood hue={hue} />
          <NowPanel note />
        </div>
        <Suggestions />
      </>
    );
  }

  return (
    <>
      <div className="desk-head">
        <h1 className="page-title">{loaded && !timers.data.length ? "Nothing running" : "Running now"}</h1>
        <div className="form-actions">
          <AppLink className="btn btn--primary" href={urls.startTimer()}>
            <Icon icon={faPlay} /> New timer
          </AppLink>
          <AppLink className="btn btn--ghost" href={urls.logSession()}>
            <Icon icon={faHistory} /> Log past session
          </AppLink>
        </div>
      </div>
      <div className="desk">
        <div className="desk-main">
          {timers.isPending ? <Skeleton lines={6} height="2rem" /> : null}
          {loaded && !timers.data.length ? <p className="empty">Start a timer and its note opens here. Everything you write is saved as you go.</p> : null}
          {(timers.data ?? []).map((timer) => (
            <Writing key={timer.uuid ?? timer.id} timer={timer} hue={hueOf(timer.project.id)} />
          ))}
        </div>
        <aside className="desk-side">
          <Suggestions />
        </aside>
      </div>
    </>
  );
}

function Writing({ timer, hue }: { timer: Timer; hue: string }) {
  return (
    <article className={`writing ${hue}`} aria-label={`Running timer: ${timer.project.name}`}>
      <header className="writing-head">
        <div>
          <TimerName timer={timer} />
          <p className="muted">
            <span>{timerState(timer)}</span> since {formatTime(timer.start, false)}
          </p>
        </div>
        <p className="writing-clock">
          <Clock start={timer.start} />
        </p>
      </header>
      <AutoStop timer={timer} />
      <TimerNoteEditor timer={timer} />
      <TimerReminders timer={timer} />
      <TimerActions timer={timer} />
    </article>
  );
}
