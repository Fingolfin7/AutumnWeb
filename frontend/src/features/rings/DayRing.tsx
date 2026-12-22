import { arcPath, pointAt, type Arc } from "./rings";

/* One day as a single ring of the clock (noon at the top, as on the dial),
   with its date in the middle. */
export function DayRing({ date, arcs }: { date: string; arcs: Pick<Arc, "from" | "to" | "hue">[] }) {
  return (
    <svg className="day-ring" viewBox="0 0 100 100" aria-hidden="true">
      <circle cx="50" cy="50" r="50" className="dial-disc" />
      <circle cx="50" cy="50" r="42" className="day-ring-track" />
      {arcs.map((arc, index) => (
        <path key={index} className={`day-ring-arc hue-${arc.hue}`} d={arcPath(arc.from, Math.max(arc.to, arc.from + 8), 42, 50)} />
      ))}
      {[0, 6, 12, 18].map((hour) => {
        const [x1, y1] = pointAt(hour * 60, 36, 50);
        const [x2, y2] = pointAt(hour * 60, 33, 50);
        return <line key={hour} className="dial-tick" x1={x1} y1={y1} x2={x2} y2={y2} />;
      })}
      <text x="50" y="51.5" className="day-ring-date">
        {Number(date.slice(8))}
      </text>
    </svg>
  );
}
