import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import { formatDayDate, formatJournalDuration } from "@/lib/format";
import { fmtHours } from "./data";
import { angleOf, minuteAt, NAMED, type Arc, type Ring, type RingsModel } from "./rings";
import { token } from "./theme";

const GROW_MS = 1100;
const clock = (minute: number) => `${String(Math.floor(minute / 60) % 24).padStart(2, "0")}:${String(Math.floor(minute % 60)).padStart(2, "0")}`;

interface Hover {
  ring: Ring;
  index: number;
  arc?: Arc;
  x: number;
  y: number;
}

/* Noon up, midnight down, the first day at the heart and the latest under the
   bark. It grows outward once when it opens. */
export function RingsChart({ model, label }: { model: RingsModel; label?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState(0);
  const [only, setOnly] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const [hover, setHover] = useState<Hover | null>(null);
  const colors = useMemo(() => new Map(model.series.map((series) => [series.name, series.color])), [model]);
  const shown = only ?? pinned;
  const grown = useRef<RingsModel | null>(null);

  useEffect(() => {
    const node = box.current;
    if (!node) return;
    const observer = new ResizeObserver(() => setSize(Math.floor(node.clientWidth)));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const count = model.rings.length;
  const outer = size / 2 - 22;
  const inner = outer * (count < 20 ? 0.3 : 0.1);
  const pitch = (outer - inner) / count;

  useEffect(() => {
    const node = canvas.current;
    const context = node?.getContext("2d");
    if (!node || !context || !size) return;
    const ratio = window.devicePixelRatio || 1;
    node.width = node.height = size * ratio;
    const centre = size / 2;
    const width = Math.max(0.7, Math.min(pitch * 0.78, 18));

    const draw = (upTo: number) => {
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.clearRect(0, 0, size, size);
      context.fillStyle = "rgba(0, 0, 0, .32)";
      context.beginPath();
      context.arc(centre, centre, centre, 0, 2 * Math.PI);
      context.fill();

      context.font = `600 12px ${token("--font-ui")}`;
      context.textAlign = "center";
      context.textBaseline = "middle";
      for (let hour = 0; hour < 24; hour++) {
        const x = centre + (centre - 11) * Math.cos(angleOf(hour * 60));
        const y = centre + (centre - 11) * Math.sin(angleOf(hour * 60));
        context.fillStyle = token(hour % 6 ? "--muted" : "--ink-2");
        if (hour % 6) context.fillRect(x - 0.75, y - 0.75, 1.5, 1.5);
        else context.fillText(String(hour || 24), x, y);
      }

      /* Where a month (or, over years, a year) begins. */
      const marks = count > 400 ? 4 : 7;
      context.lineWidth = 1;
      context.strokeStyle = token("--hairline-2");
      model.rings.forEach((ring, index) => {
        if (index > upTo || !index || ring.day.slice(0, marks) === model.rings[index - 1]!.day.slice(0, marks)) return;
        context.beginPath();
        context.arc(centre, centre, inner + pitch * index, 0, 2 * Math.PI);
        context.stroke();
      });

      context.lineWidth = width;
      model.rings.slice(0, Math.ceil(upTo)).forEach((ring, index) => {
        const radius = inner + pitch * (index + 0.5);
        for (const arc of ring.arcs) {
          context.globalAlpha = shown && arc.name !== shown ? 0.1 : count > 400 ? 0.85 : 1;
          context.strokeStyle = colors.get(arc.name)!;
          context.beginPath();
          context.arc(centre, centre, radius, angleOf(arc.from), angleOf(Math.max(arc.to, arc.from + 4)));
          context.stroke();
        }
      });
      context.globalAlpha = 1;
    };

    if (grown.current === model || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      draw(count);
      grown.current = model;
      return;
    }
    let frame = 0;
    const began = performance.now();
    const step = (now: number) => {
      const at = Math.min(1, (now - began) / GROW_MS);
      draw(count * (1 - (1 - at) ** 3));
      if (at < 1) frame = requestAnimationFrame(step);
      else grown.current = model;
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [model, size, shown, colors, count, inner, pitch]);

  /* A finger's "leave" is just the lift, so its tip stays until a tap elsewhere. */
  useEffect(() => {
    const away = (event: globalThis.PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) setHover(null);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, []);

  const onMove = (event: PointerEvent) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - bounds.left;
    const y = event.clientY - bounds.top;
    const dx = x - size / 2;
    const dy = y - size / 2;
    const index = Math.floor((Math.hypot(dx, dy) - inner) / pitch);
    const ring = model.rings[index];
    if (!ring) return setHover(null);
    const minute = minuteAt(dx, dy);
    const within = (r: Ring) => r.arcs.find((arc) => minute >= arc.from - 3 && minute <= arc.to + 3 && (!shown || arc.name === shown));
    /* Rings thinner than a finger: the nearest session within three pixels wins. */
    for (let away = 0; away * pitch <= 3 || away === 0; away++) {
      for (const at of [index - away, index + away]) {
        const near = model.rings[at];
        const arc = near && within(near);
        if (arc) return setHover({ ring: near, index: at, arc, x, y });
      }
    }
    setHover({ ring, index, x, y });
  };

  const rest = model.series.slice(NAMED);
  return (
    <div className="rings">
      <div className="rings-box" ref={box} onPointerMove={onMove} onPointerDown={onMove} onPointerLeave={(event) => event.pointerType === "mouse" && setHover(null)}>
        <canvas id={label ? undefined : "chart"} ref={canvas} style={{ width: size, height: size }} role="img" aria-label={`${label ?? "Tracked time"}: ${count} days as rings of a 24-hour clock`} />
        {hover ? (
          <>
            <span className="rings-hover" style={{ inset: size / 2 - inner - pitch * (hover.index + 0.5) }} />
            <div className={`rings-tip${hover.x > size / 2 ? " is-left" : ""}`} style={{ left: hover.x, top: hover.y }}>
              <b>{formatDayDate(hover.ring.day)}</b>
              {hover.arc ? (
                <span>
                  <i style={{ background: colors.get(hover.arc.name) }} /> {hover.arc.name}, {clock(hover.arc.from)} to {clock(hover.arc.to)}
                </span>
              ) : (
                <span>{hover.ring.arcs.length ? `${formatJournalDuration(hover.ring.arcs.reduce((sum, arc) => sum + arc.to - arc.from, 0))} tracked` : "Nothing tracked"}</span>
              )}
            </div>
          </>
        ) : null}
      </div>
      <div className="rings-key">
        <p>
          Each ring is a day, the oldest at the centre. Read round it like a 24-hour clock: noon at the top, midnight at the bottom.
        </p>
        <ul>
          {model.series.slice(0, NAMED).map((series) => (
            <li key={series.name}>
              <button
                type="button"
                aria-pressed={pinned === series.name}
                className={shown && shown !== series.name ? "is-dim" : undefined}
                onPointerEnter={(event) => event.pointerType === "mouse" && setOnly(series.name)}
                onPointerLeave={() => setOnly(null)}
                onClick={() => setPinned(pinned === series.name ? null : series.name)}
              >
                <i style={{ background: series.color }} />
                <span>{series.name}</span>
                <b>{fmtHours(series.hours)}</b>
              </button>
            </li>
          ))}
        </ul>
        {rest.length ? <p className="muted">and {rest.length} more, {fmtHours(rest.reduce((sum, series) => sum + series.hours, 0))}</p> : null}
      </div>
    </div>
  );
}
