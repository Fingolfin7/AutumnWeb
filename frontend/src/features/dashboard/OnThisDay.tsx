import { useState, type CSSProperties } from "react";
import { faBookOpen } from "@fortawesome/free-solid-svg-icons";
import { Disclose } from "@/components/Disclose";
import { formatDayDate, formatJournalDuration, parseDateish, pluralize } from "@/lib/format";
import { SessionBand } from "@/features/sessions/SessionBand";
import { useOnThisDay, type MemoryDay } from "./api";
import { highlight, openingDay, yearsAgo } from "./memories";

const yearOf = (date: string) => Number(date.slice(0, 4));

/* What you were doing on today's date in earlier years, read as a journal
   page. Hidden when no earlier year has anything on this day. */
export function OnThisDay() {
  const { data } = useOnThisDay();
  const [picked, setPicked] = useState<string | null>(null);
  if (!data?.days.length) return null;
  const day = data.days.find((d) => d.date === picked) ?? openingDay(data.days)!;
  const longest = Math.max(...data.days.map((d) => d.total_minutes), 1);
  const today = parseDateish(data.date)!.toLocaleDateString("en-GB", { day: "numeric", month: "long" });

  return (
    <Disclose id="home-on-this-day" icon={faBookOpen} iconClass="text-orange" title="On this day" summary={today}>
      <div className="otd-page">
        <div className="otd-rail" role="group" aria-label="Year">
          {[...data.days].reverse().map((d) => (
            <button key={d.date} type="button" className="otd-stop" aria-pressed={d === day} onClick={() => setPicked(d.date)}>
              <span
                className="otd-dot"
                style={{ "--dot": `${0.45 + 0.45 * Math.sqrt(d.total_minutes / longest)}rem` } as CSSProperties}
              />
              {yearOf(d.date)}
            </button>
          ))}
          <span className="otd-stop otd-stop--today">
            <span className="otd-dot" />
            Today
          </span>
        </div>
        <Memory key={day.date} day={day} years={yearOf(data.date) - yearOf(day.date)} />
      </div>
    </Disclose>
  );
}

function Memory({ day, years }: { day: MemoryDay; years: number }) {
  const [all, setAll] = useState(false);
  const shown = all ? day.sessions : [highlight(day)];
  const hidden = day.sessions.length - shown.length;
  return (
    <div className="otd-day">
      <h2 className="otd-title">{yearsAgo(years)}</h2>
      <p className="otd-when">
        {formatDayDate(day.date)} · <strong>{formatJournalDuration(day.total_minutes)}</strong> over {pluralize(day.sessions.length, "session")}
      </p>
      <ul className="band-list">
        {shown.map((session) => (
          <SessionBand key={session.id} session={session} clamp />
        ))}
      </ul>
      {hidden > 0 ? (
        <button type="button" className="quiet-link otd-more" onClick={() => setAll(true)}>
          Show {pluralize(hidden, "more session")}
        </button>
      ) : null}
    </div>
  );
}
