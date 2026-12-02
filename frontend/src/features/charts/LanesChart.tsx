import { useState, type CSSProperties } from "react";
import { fmtHours } from "./data";
import { cellTitle, type LanesModel } from "./lanes";

/* One lane per project, one cell per week or month worked. Opacity says how
   much, on one scale for every lane (the busiest cell of any lane is full),
   with a floor so the quietest nonzero cell still shows. Gaps stay empty.
   Plain HTML: only the nonzero cells are elements, placed by index. */
const FLOOR = 0.3;

export function Lanes({ model }: { model: LanesModel }) {
  const [note, setNote] = useState("");
  const columns = model.buckets.length;
  const grid = { "--columns": columns, "--cell": model.bucket === "week" ? "1.35rem" : "2.6rem" } as CSSProperties;

  return (
    <div className="lanes" style={grid}>
      <div className="lanes-scroll">
        <div className="lanes-grid" role="list" aria-label={`Projects over time, by ${model.bucket}`}>
          <div className="lanes-row lanes-row--head" aria-hidden="true">
            <span className="lanes-label" />
            <span className="lanes-track">
              {model.ticks.map((tick) => (
                <span key={tick.index} className="lanes-tick" style={{ "--i": tick.index } as CSSProperties}>
                  {tick.label}
                </span>
              ))}
            </span>
          </div>
          {model.lanes.map((lane) => (
            <div
              key={lane.name}
              className="lanes-row"
              role="listitem"
              tabIndex={0}
              aria-label={`${lane.name}: ${fmtHours(lane.total)} over ${lane.cells.length} ${model.bucket}${lane.cells.length === 1 ? "" : "s"}`}
              style={{ "--lane": lane.color } as CSSProperties}
            >
              <span className="lanes-label">
                <span className="lanes-name" title={`${lane.name} · ${fmtHours(lane.total)}`}>
                  {lane.name}
                </span>
                <span className="lanes-total">{fmtHours(lane.total)}</span>
              </span>
              <span className="lanes-track">
                {lane.cells.map((cell) => {
                  const text = cellTitle(model, lane, cell, fmtHours(cell.hours));
                  return (
                    <span
                      key={cell.index}
                      className="lanes-cell"
                      title={text}
                      aria-label={text}
                      onMouseEnter={() => setNote(text)}
                      onClick={() => setNote(text)}
                      style={{ "--i": cell.index, opacity: FLOOR + (1 - FLOOR) * Math.sqrt(cell.hours / model.max) } as CSSProperties}
                    />
                  );
                })}
              </span>
            </div>
          ))}
        </div>
      </div>
      <p className="lanes-note muted" aria-live="polite">
        {note || `Each cell is a ${model.bucket}; the stronger the colour, the more hours (one scale for every lane). Hover or tap a cell for its hours.`}
      </p>
    </div>
  );
}
