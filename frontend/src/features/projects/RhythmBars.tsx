import { formatJournalDuration } from "@/lib/format";
import { WEEKS } from "./rhythm";

/* Half a year of a project, one bar a week, this week last. The scale is the
   project's own busiest week. */
export function Rhythm({ weeks, name }: { weeks: number[] | undefined; name: string }) {
  const max = Math.max(1, ...(weeks ?? []));
  const label = (index: number) => (index === WEEKS - 1 ? "This week" : index === WEEKS - 2 ? "Last week" : `${WEEKS - 1 - index} weeks ago`);
  return (
    <div className="rhythm" role="img" aria-label={`${name}, hours a week over the last six months`}>
      {(weeks ?? Array<number>(WEEKS).fill(0)).map((hours, index) => (
        <span key={index} title={`${label(index)}: ${hours ? formatJournalDuration(hours * 60) : "nothing"}`}>
          <i style={{ height: hours ? `${Math.max(4, (hours / max) * 100)}%` : 0 }} />
        </span>
      ))}
    </div>
  );
}
