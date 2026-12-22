import { useState } from "react";
import { faBookOpen } from "@fortawesome/free-solid-svg-icons";
import { Disclose } from "@/components/Disclose";
import { formatDayDate, formatJournalDuration, parseDateish, pluralize } from "@/lib/format";
import { SessionBand } from "@/features/sessions/SessionBand";
import { useOnThisDay, type MemoryDay } from "./api";
import { highlight, openingDay, yearsAgo } from "./memories";

const yearOf = (date: string) => Number(date.slice(0, 4));

/* What you were doing on today's date in an earlier year: one journal entry,
   with the rest of its day a click away. Hidden when no earlier year has
   anything on this day. */
export function OnThisDay() {
  const { data } = useOnThisDay();
  const [picked, setPicked] = useState<string | null>(null);
  if (!data?.days.length) return null;
  const day = data.days.find((d) => d.date === picked) ?? openingDay(data.days)!;
  const today = parseDateish(data.date)!.toLocaleDateString("en-GB", { day: "numeric", month: "long" });

  return (
    <Disclose id="home-on-this-day" icon={faBookOpen} iconClass="text-orange" title="On this day" summary={today}>
      <div className="otd-page">
        {data.days.length > 1 ? (
          <div className="range-tabs" role="group" aria-label="Year">
            {[...data.days].reverse().map((d) => (
              <button
                key={d.date}
                type="button"
                className={`range-tab${d === day ? " is-active" : ""}`}
                aria-pressed={d === day}
                onClick={() => setPicked(d.date)}
              >
                {yearOf(d.date)}
              </button>
            ))}
          </div>
        ) : null}
        <Memory key={day.date} day={day} years={yearOf(data.date) - yearOf(day.date)} />
      </div>
    </Disclose>
  );
}

function Memory({ day, years }: { day: MemoryDay; years: number }) {
  const [all, setAll] = useState(false);
  return (
    <div className="otd-day">
      <h2 className="otd-title">{yearsAgo(years)}</h2>
      <p className="otd-when">
        {formatDayDate(day.date)} · <strong>{formatJournalDuration(day.total_minutes)}</strong> over {pluralize(day.sessions.length, "session")}
      </p>
      <ul className="band-list">
        {(all ? day.sessions : [highlight(day)]).map((session) => (
          <SessionBand key={session.id} session={session} clamp={!all} />
        ))}
      </ul>
      {day.sessions.length > 1 ? (
        <button type="button" className="quiet-link otd-more" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Show less" : "Read the whole day"}
        </button>
      ) : null}
    </div>
  );
}
