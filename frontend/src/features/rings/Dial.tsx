import { memo, type ReactNode } from "react";
import { parseInstant } from "@/lib/format";
import { useNow } from "@/features/timers/api";
import { arcPath, pointAt, useRecentRings, type Arc, type Ring } from "./rings";

const SIZE = 400;
const C = SIZE / 2;
const TODAY = 172;
const PAST = 13;
const minuteOf = (date: Date) => date.getHours() * 60 + date.getMinutes() + date.getSeconds() / 60;

export interface LiveArc {
  start: string;
  hue: string;
}

/* The clock face of the "now" column: today is the thick outer ring, the
   thirteen days before it are the thin ones inside, and whatever is running
   grows along the rim. The middle is for the caller. */
export function Dial({ live, children }: { live: LiveArc[]; children?: ReactNode }) {
  const rings = useRecentRings(PAST + 1);
  return (
    <div className="dial">
      <svg className="dial-face" viewBox={`0 0 ${SIZE} ${SIZE}`} aria-hidden="true">
        <circle cx={C} cy={C} r={C} className="dial-disc" />
        <Face />
        <Past rings={rings} />
        <LiveArcs live={live} />
      </svg>
      <div className="dial-centre">{children}</div>
    </div>
  );
}

const Face = memo(function Face() {
  return (
    <>
      {Array.from({ length: 24 }, (_, hour) => {
        const [x1, y1] = pointAt(hour * 60, 194, C);
        if (hour % 6 === 0) {
          const [x, y] = pointAt(hour * 60, 189.5, C);
          return (
            <text key={hour} className="dial-hour" x={x} y={y}>
              {hour || 24}
            </text>
          );
        }
        const [x2, y2] = pointAt(hour * 60, 187, C);
        return <line key={hour} className="dial-tick" x1={x1} y1={y1} x2={x2} y2={y2} />;
      })}
    </>
  );
});

const Past = memo(function Past({ rings }: { rings: Ring[] }) {
  const radius = (index: number) => (index === rings.length - 1 ? TODAY : 158 - (rings.length - 2 - index) * 3.6);
  return (
    <>
      {rings.map((ring, index) => {
        const today = index === rings.length - 1;
        const r = radius(index);
        return (
          <g key={ring.day} className={today ? "dial-today" : "dial-past"}>
            <circle cx={C} cy={C} r={r} className="dial-track" />
            {ring.arcs.map((arc: Arc, i) => (
              <path key={i} className={`dial-arc hue-${arc.hue}`} d={arcPath(arc.from, Math.max(arc.to, arc.from + 4), r, C)} />
            ))}
          </g>
        );
      })}
    </>
  );
});

function LiveArcs({ live }: { live: LiveArc[] }) {
  const now = new Date(useNow(15_000));
  const at = minuteOf(now);
  const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const [x1, y1] = pointAt(at, 162, C);
  const [x2, y2] = pointAt(at, 200, C);
  return (
    <>
      {live.map((arc) => {
        const start = parseInstant(arc.start);
        if (!start) return null;
        const from = start < midnight ? 0 : minuteOf(start);
        return <path key={arc.start + arc.hue} className={`dial-arc dial-arc--live ${arc.hue}`} d={arcPath(from, Math.max(at, from + 3), TODAY, C)} />;
      })}
      <line className="dial-now" x1={x1} y1={y1} x2={x2} y2={y2} />
    </>
  );
}
