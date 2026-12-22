import { useState } from "react";
import { faCalendarAlt, faHistory } from "@fortawesome/free-solid-svg-icons";
import { Disclose } from "@/components/Disclose";
import { ErrorState, Skeleton } from "@/components/states";
import { AppLink, urls } from "@/app/links";
import { useWide } from "@/app/theme";
import { formatJournalDuration, pluralize } from "@/lib/format";
import { Flood, NowPanel, useFeaturedTimer } from "@/features/timers/NowPanel";
import { useNow, useTimers } from "@/features/timers/api";
import { JournalDay, SessionBand } from "@/features/sessions/SessionBand";
import { useHue } from "@/lib/hue";
import { CommitmentsPanel } from "./CommitmentsPanel";
import { DayAgenda } from "./DayAgenda";
import { OnThisDay } from "./OnThisDay";
import { ProjectHealth } from "./ProjectHealth";
import { useDashboard, useRefreshOnRunningChange, useTimeline, type Dashboard, type TimelineRange } from "./api";

/* Today: the date and where the time stands, the day drawn to scale beside
   what was promised and what was written. On a phone the running timer comes
   first; on the desk it is already in the column. */
export default function HomePage() {
  const dashboard = useDashboard();
  const timers = useTimers();
  const wide = useWide();
  useRefreshOnRunningChange(timers.data);
  return (
    <>
      {wide ? null : <NowHero />}
      {dashboard.isPending ? (
        <Skeleton lines={6} height="2rem" />
      ) : dashboard.isError ? (
        <ErrorState error={dashboard.error} onRetry={() => void dashboard.refetch()} />
      ) : (
        <Today data={dashboard.data} />
      )}
    </>
  );
}

function NowHero() {
  const { featured } = useFeaturedTimer();
  const hueOf = useHue();
  const hue = featured ? hueOf(featured.project.id) : "is-idle";
  return (
    <div className={`now-hero ${hue}`}>
      <Flood hue={hue} />
      <NowPanel />
    </div>
  );
}

function Today({ data }: { data: Dashboard }) {
  const [range, setRange] = useState<TimelineRange>("today");
  const timeline = useTimeline(range, data.timeline);
  const today = new Date();
  const streak = data.daily_streak.current_streak;
  /* The server's totals are finished sessions; add what is running. */
  const now = useNow(30_000);
  const midnight = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
  const running = (useTimers().data ?? []).reduce((sum, timer) => sum + Math.max(0, now - Math.max(midnight, Date.parse(timer.start))) / 60_000, 0);
  const tracked = data.today_total + running;
  return (
    <div className={`today today--${range}`}>
      <header className="today-head">
        <h1 className="today-date">
          {today.toLocaleDateString("en-GB", { weekday: "long" })} <span>{today.toLocaleDateString("en-GB", { day: "numeric", month: "long" })}</span>
        </h1>
        <p className="today-sum">
          {tracked >= 1 ? <><b>{formatJournalDuration(tracked)}</b> today, </> : "Nothing logged yet today, "}
          <b>{formatJournalDuration(data.week_total + running)}</b> this week.{streak > 1 ? <> <b>{streak} days</b> in a row.</> : null}
        </p>
      </header>
      <div className="today-day">{timeline.data ? <DayAgenda timeline={timeline.data} range={range} onRange={setRange} /> : <Skeleton lines={8} height="2rem" />}</div>
      <div className="today-side">
        <CommitmentsPanel items={data.commitments} />
        <ProjectHealth items={data.project_health} />
        <Disclose id="home-recent" className="session-list" icon={faHistory} title="Latest entries">
          {data.recent_sessions.length ? (
            <>
              {data.recent_sessions.map((day) => (
                <JournalDay key={day.date} date={day.date} minutes={day.total_minutes} sessions={day.sessions}>
                  {day.sessions.map((session) => (
                    <SessionBand key={session.id} session={session} />
                  ))}
                </JournalDay>
              ))}
              <p className="slab-foot">
                <AppLink className="text-link" href={urls.sessions()}>
                  Open the journal
                </AppLink>
              </p>
            </>
          ) : (
            <p className="empty">
              No sessions yet. <AppLink href={urls.startTimer()}>Start a timer</AppLink> to begin tracking.
            </p>
          )}
        </Disclose>
        <OnThisDay />
      </div>
      <div className="today-activity">
        <ActivityPanel streak={data.daily_streak} />
      </div>
    </div>
  );
}

const ACTIVITY_RANGES = [
  { days: 7, label: "Week" },
  { days: 14, label: "2 weeks" },
  { days: 30, label: "Month" },
];

function ActivityPanel({ streak }: { streak: Dashboard["daily_streak"] }) {
  const [days, setDays] = useState(30);
  const cells = streak.recent_days.slice(-days);
  return (
    <Disclose id="home-activity" icon={faCalendarAlt} title="Days worked" summary={streak.current_streak ? `${pluralize(streak.current_streak, "day")} in a row` : undefined}>
      <div className="activity">
        <div className="range-tabs" role="tablist" aria-label="Activity range">
          {ACTIVITY_RANGES.map((option) => (
            <button key={option.days} className={`range-tab${days === option.days ? " is-active" : ""}`} type="button" role="tab" aria-selected={days === option.days} onClick={() => setDays(option.days)}>
              {option.label}
            </button>
          ))}
        </div>
        <div className="cal">
          <div className="cal-head">
            {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => (
              <span key={d}>{d}</span>
            ))}
          </div>
          <div className="cal-grid">
            {cells.map((day, index) => {
              const date = new Date(`${day.date}T12:00:00`);
              const title = `${date.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric" })}${day.active ? ", tracked" : ""}`;
              return (
                <span key={day.date} className={`cal-cell ${day.active ? "is-active" : "is-inactive"}`} title={title} style={index === 0 ? { gridColumnStart: day.weekday + 1 } : undefined}>
                  {date.getDate()}
                </span>
              );
            })}
          </div>
        </div>
      </div>
    </Disclose>
  );
}
