import { useState, type CSSProperties } from "react";
import { AppLink, urls } from "@/app/links";
import { formatJournalDuration, formatTime, formatTimeRange, localDateKey, parseInstant } from "@/lib/format";
import { useHue } from "@/lib/hue";
import { useNow } from "@/features/timers/api";
import { useQueuedOps } from "@/api/meta";
import { pendingSessions } from "@/features/sessions/api";
import { SessionNote } from "@/components/SessionNote";
import { agendaDays, hoursShown, minuteOfDay, type AgendaBlock } from "./agenda";
import type { Timeline, TimelineRange } from "./api";

/* start/end are the gap's exact instants. A timeline saved on this device
   before the server sent them has neither, and offers nothing to log. */
type Gap = Timeline["gaps"][number] & { start?: string | null; end?: string | null };

interface GapAction {
  href: string;
  range: string;
  duration: string;
  start: Date;
  end: Date;
}

export function gapAction(gap: Gap): GapAction | null {
  const start = parseInstant(gap.start);
  const end = parseInstant(gap.end);
  if (!gap.start || !gap.end || !start || !end || end.getTime() <= start.getTime()) return null;
  return {
    href: urls.logSession({ start: gap.start, end: gap.end, next: urls.home() }),
    range: `${formatTime(start, false)}–${formatTime(end, false)}`,
    duration: gap.label,
    start,
    end,
  };
}

const RANGES: { key: TimelineRange; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "d3", label: "3 days" },
  { key: "wk", label: "Week" },
];

type Vars = CSSProperties & Record<`--${string}`, string | number>;

/* The day drawn to scale: hours down the side, each session a block in its
   project's colour, untracked stretches ready to fill in. Three days or a week
   put the days side by side. Pick a block to read its note below. */
export function DayAgenda({ timeline, range, onRange }: { timeline: Timeline; range: TimelineRange; onRange: (range: TimelineRange) => void }) {
  const now = useNow(30_000);
  const hueOf = useHue();
  const queued = pendingSessions(useQueuedOps());
  const [picked, setPicked] = useState<string | null>(null);

  /* The days the server answered for, which trail the tabs by a moment. */
  const days: string[] = [];
  for (let day = new Date(`${timeline.start_date}T12:00:00`); localDateKey(day) <= timeline.end_date; day.setDate(day.getDate() + 1)) days.push(localDateKey(day));
  const dayCount = days.length;
  const blocks = agendaDays(timeline, days, now);
  const today = localDateKey(new Date(now));
  const at = days.includes(today) ? minuteOfDay(new Date(now)) : null;
  const [from, to] = hoursShown(blocks, dayCount === 1 ? at : null);
  const top = (minute: number) => (minute / 60 - from).toFixed(4);
  const gaps = timeline.gaps.flatMap((gap) => {
    const action = gapAction(gap);
    /* Already logged offline over it: nothing left to offer. */
    const waiting = queued.some((session) => Date.parse(session.start) < Date.parse(gap.end) && Date.parse(session.end ?? "") > Date.parse(gap.start));
    return action && !waiting ? [action] : [];
  });
  const all = [...blocks.values()].flat();
  const open = all.find((item) => item.key === picked);

  return (
    <section className={`agenda agenda--${range}`} id="day-timeline" aria-label="Timeline">
      <header className="agenda-head">
        <h2 className={timeline.is_multi_day ? "agenda-total" : "sr-only"}>{timeline.is_multi_day ? `${formatJournalDuration(timeline.tracked_minutes)} tracked` : "The day so far"}</h2>
        <div className="range-tabs" role="tablist" aria-label="Timeline range">
          {RANGES.map((option) => (
            <button key={option.key} className={`range-tab${range === option.key ? " is-active" : ""}`} type="button" role="tab" aria-selected={range === option.key} onClick={() => onRange(option.key)}>
              {option.label}
            </button>
          ))}
        </div>
      </header>

      <div className="agenda-grid" style={{ "--hours": to - from, "--days": dayCount } as Vars}>
        {dayCount > 1 ? (
          <div className="agenda-days" aria-hidden="true">
            {days.map((day) => {
              const date = new Date(`${day}T12:00:00`);
              return (
                <span key={day} className={day === today ? "is-today" : undefined}>
                  {date.toLocaleDateString("en-GB", { weekday: "short" })} <b>{date.getDate()}</b>
                </span>
              );
            })}
          </div>
        ) : null}
        <div className="agenda-plot">
          {Array.from({ length: to - from + 1 }, (_, index) => (
            <div key={index} className="agenda-hour" style={{ "--at": index } as Vars} aria-hidden="true">
              {/* The time now has a flag of its own; leave it room. */}
              {dayCount === 1 && at !== null && Math.abs(at - (from + index) * 60) < 16 ? null : <span>{String((from + index) % 24).padStart(2, "0")}</span>}
            </div>
          ))}
          {days.map((day, index) => (
            <div key={day} className="agenda-day" style={{ "--day": index } as Vars}>
              {gaps
                .filter((gap) => localDateKey(gap.start) === day)
                .map((gap) => {
                  const start = minuteOfDay(gap.start);
                  const end = localDateKey(gap.end) === day ? minuteOfDay(gap.end) : 1440;
                  return (
                    <AppLink key={gap.href} className="agenda-gap" href={gap.href} aria-label={`Log ${gap.range}, ${gap.duration} untracked`} title={`Log ${gap.range}`} style={{ "--at": top(start), "--span": ((end - start) / 60).toFixed(4) } as Vars}>
                      {end - start >= 25 ? <span>Log {gap.duration}</span> : null}
                    </AppLink>
                  );
                })}
              {(blocks.get(day) ?? []).map((item) => (
                <Block key={item.key} item={item} hue={hueOf(item.project.id)} top={top(item.from)} open={item.key === picked} onPick={() => setPicked(item.key === picked ? null : item.key)} wide={dayCount === 1} />
              ))}
              {day === today && at !== null && at >= from * 60 && at <= to * 60 ? (
                <div className="agenda-now" style={{ "--at": top(at) } as Vars} aria-hidden="true">
                  <span>{formatTime(new Date(now), false)}</span>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      </div>

      {open ? <Detail item={open} hue={hueOf(open.project.id)} now={now} onClose={() => setPicked(null)} /> : null}
      {!all.length ? (
        <p className="empty">
          {timeline.is_multi_day ? "Nothing tracked in this range." : "Nothing tracked today yet."} <AppLink href={urls.startTimer()}>Start a timer</AppLink> and the day fills in as you go.
        </p>
      ) : null}
    </section>
  );
}

function Block({ item, hue, top, open, wide, onPick }: { item: AgendaBlock; hue: string; top: string; open: boolean; wide: boolean; onPick: () => void }) {
  const minutes = item.to - item.from;
  const duration = item.block.is_live ? formatJournalDuration(minutes) : item.block.duration_label;
  /* Whole lines only, by the phone's shorter hours. */
  const lines = Math.floor(((minutes / 60) * 46 - 46) / 22);
  const note = wide && lines > 0 ? plain(item.block.note_html) : "";
  return (
    <button
      type="button"
      className={`agenda-block ${hue}${item.block.is_live ? " is-live" : ""}${minutes < 40 ? " is-short" : ""}`}
      aria-expanded={open}
      aria-label={`${item.project.name}${item.block.label ? `, ${item.block.label}` : ""}, ${duration}${item.block.is_live ? ", running" : ""}`}
      onClick={onPick}
      style={{ "--at": top, "--span": (minutes / 60).toFixed(4), "--column": item.column, "--columns": item.columns } as Vars}
    >
      <span className="agenda-name">{item.project.name}</span> <span className="agenda-duration">{duration}</span>
      {item.block.label && minutes >= 62 ? <span className="agenda-subs">{item.block.label}</span> : null}
      {note ? <span className="agenda-note" style={{ WebkitLineClamp: lines }}>{note}</span> : null}
    </button>
  );
}

const plain = (html: string | null | undefined) => (html ? (new DOMParser().parseFromString(html, "text/html").body.textContent ?? "").trim() : "");

function Detail({ item, hue, now, onClose }: { item: AgendaBlock; hue: string; now: number; onClose: () => void }) {
  const { block, project } = item;
  return (
    <div className={`agenda-detail ${hue}`}>
      <p className="agenda-detail-head">
        <span className="swatch" />
        <AppLink href={urls.updateProject(project.id)}>{project.name}</AppLink>
        <span className="muted">{formatTimeRange(block.start, block.is_live ? new Date(now) : block.end)}</span>
      </p>
      {block.label ? <p className="muted">{block.label}</p> : null}
      {block.note_html ? <SessionNote html={block.note_html} /> : <p className="muted">No note.</p>}
      <p className="agenda-detail-actions">
        {block.is_live ? <AppLink className="text-link" href={urls.timers()}>Open the timer</AppLink> : <AppLink className="text-link" href={urls.updateSession(block.session_id)}>Edit session</AppLink>}
        <button type="button" className="text-link" onClick={onClose}>
          Close
        </button>
      </p>
    </div>
  );
}
