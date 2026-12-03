import { useState, type FormEvent } from "react";
import { faPlus, faTimes } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { useToast } from "@/app/toasts";
import { formatJournalDuration, formatShortDate } from "@/lib/format";
import type { ProjectDetail } from "@/api/types";
import { failure, useDeleteReading, useLogReading, useReadings } from "./api";
import { budgetUsed, deadline, formatValue, metricProgress, withUnit, type MetricKind } from "./plan";

type Reading = NonNullable<ReturnType<typeof useReadings>["data"]>[number];

/* The project's plan, under its brief: when it's due, how much of its time
   budget is spent, and where its number stands. Only what's set is shown;
   with nothing set, one quiet line offers to add it. */
export function ProjectPlan({ project, onEdit }: { project: ProjectDetail; onEdit: () => void }) {
  const open = project.status === "active" || project.status === "paused";
  const has = project.due_date || project.estimate_minutes || project.metric;
  if (!has) {
    return open ? (
      <p className="plan-empty">
        <button type="button" className="quiet-link" onClick={onEdit}>
          Add a deadline, a time budget or a number to track
        </button>
      </p>
    ) : null;
  }
  return (
    <section className={`slab plan${project.metric ? " plan--metric" : ""}`} aria-label="Plan">
      {project.due_date ? <DeadlineTile due={project.due_date} finished={!open} /> : null}
      {project.estimate_minutes ? <BudgetTile used={project.total_minutes} estimate={project.estimate_minutes} /> : null}
      {project.metric ? <MetricTile project={project} /> : null}
    </section>
  );
}

function DeadlineTile({ due, finished }: { due: string; finished: boolean }) {
  const when = deadline(due);
  return (
    <div className="plan-tile">
      <p className="stat-label">Due</p>
      <p className="plan-value text-cyan">{formatShortDate(due)}</p>
      <p className={`plan-sub${finished ? "" : ` plan-tone--${when.tone}`}`}>{finished ? "closed" : when.label}</p>
    </div>
  );
}

function BudgetTile({ used, estimate }: { used: number; estimate: number }) {
  const share = budgetUsed(used, estimate);
  const over = used - estimate;
  return (
    <div className="plan-tile">
      <p className="stat-label">Time budget</p>
      <p className="plan-value">
        <span className="text-green">{formatJournalDuration(used)}</span>
        <span className="plan-of"> of {formatJournalDuration(estimate)}</span>
      </p>
      <div className="meter" aria-hidden="true">
        <div className={`meter-fill ${share > 1 ? "behind" : share >= 0.85 ? "warning" : "on-track"}`} style={{ width: `${Math.min(100, Math.round(share * 100))}%` }} />
      </div>
      <p className={`plan-sub${over > 0 ? " plan-tone--late" : ""}`}>
        {over > 0 ? `${formatJournalDuration(over)} over` : `${Math.round(share * 100)}% used · ${formatJournalDuration(-over)} left`}
      </p>
    </div>
  );
}

function MetricTile({ project }: { project: ProjectDetail }) {
  const metric = project.metric!;
  const summary = project.metric_summary;
  const readings = useReadings(project.id);
  const log = useLogReading(project.id);
  const remove = useDeleteReading(project.id);
  const toast = useToast();
  const [value, setValue] = useState("");
  const [showAll, setShowAll] = useState(false);

  const kind = metric.kind as MetricKind;
  const current = summary?.current ?? null;
  const ordered = [...(readings.data ?? [])].reverse(); // oldest first
  const firstValue = ordered[0]?.value ?? null;
  const start = kind === "latest" ? (metric.start_value ?? firstValue) : 0;
  const progress = metricProgress(kind, current, start, metric.target_value);
  const hours = project.total_minutes / 60;

  const onLog = (event: FormEvent) => {
    event.preventDefault();
    const parsed = Number(value.trim().replace(",", "."));
    if (!value.trim() || !Number.isFinite(parsed)) {
      toast.error("Enter a number to log.");
      return;
    }
    log.mutate(
      { value: parsed },
      {
        onSuccess: () => {
          setValue("");
          toast.success(`Logged ${withUnit(parsed, metric.unit)}.`);
        },
        onError: (error) => toast.error(failure("log the reading", error)),
      },
    );
  };

  let detail: string | null = null;
  if (current !== null && metric.target_value !== null) {
    const gap = metric.target_value - current;
    detail = Math.abs(gap) < 1e-9 ? "target reached" : `${withUnit(Math.abs(gap), metric.unit)} to go · target ${withUnit(metric.target_value, metric.unit)}`;
  } else if (metric.target_value !== null) {
    detail = `target ${withUnit(metric.target_value, metric.unit)}`;
  }
  let rate: string | null = null;
  if (current !== null && hours >= 1) {
    if (kind === "total") rate = `${formatValue(current / hours)}${metric.unit ? ` ${metric.unit}` : ""} per hour tracked`;
    else if (start !== null && current !== start) {
      const change = current - start;
      rate = `${change > 0 ? "+" : "−"}${withUnit(Math.abs(change), metric.unit)} over ${formatJournalDuration(project.total_minutes)} tracked`;
    }
  }

  const listed = showAll ? readings.data ?? [] : (readings.data ?? []).slice(0, 5);

  return (
    <div className="plan-tile plan-tile--metric">
      <div className="plan-metric-head">
        <div>
          <p className="stat-label">{metric.name}</p>
          <p className="plan-value plan-value--big">
            {current === null ? <span className="muted">No readings yet</span> : <span className="text-yellow">{withUnit(current, metric.unit)}</span>}
          </p>
          {detail ? <p className="plan-sub">{detail}</p> : null}
        </div>
        <form className="plan-log" onSubmit={onLog}>
          <label className="sr-only" htmlFor={`log-${project.id}`}>
            New {metric.name.toLowerCase()} reading
          </label>
          <input
            id={`log-${project.id}`}
            type="text"
            inputMode="decimal"
            placeholder={metric.unit || "value"}
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
          <button className="btn btn--ghost" type="submit" disabled={log.isPending}>
            <Icon icon={faPlus} /> Log
          </button>
        </form>
      </div>

      {progress !== null ? (
        <div className="meter" aria-label={`${Math.round(progress * 100)}% of the way to the target`}>
          <div className={`meter-fill ${progress >= 1 ? "complete" : "on-track"}`} style={{ width: `${Math.round(progress * 100)}%` }} />
        </div>
      ) : null}

      {ordered.length >= 2 ? <Sparkline readings={ordered} kind={kind} target={metric.target_value} /> : null}
      {rate ? <p className="plan-sub">{rate}</p> : null}

      {readings.data?.length ? (
        <details className="plan-readings">
          <summary>
            {readings.data.length} reading{readings.data.length === 1 ? "" : "s"}
          </summary>
          <ul>
            {listed.map((reading) => (
              <li key={reading.id}>
                <span className="plan-reading-when">{formatShortDate(reading.recorded_at ?? "")}</span>
                <span className="plan-reading-value">{withUnit(reading.value, metric.unit)}</span>
                {reading.note ? <span className="plan-reading-note">{reading.note}</span> : <span />}
                <button
                  type="button"
                  className="btn-icon"
                  title="Delete reading"
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(reading.id, { onError: (error) => toast.error(failure("delete the reading", error)) })}
                >
                  <Icon icon={faTimes} />
                  <span className="sr-only">Delete the reading from {formatShortDate(reading.recorded_at ?? "")}</span>
                </button>
              </li>
            ))}
          </ul>
          {!showAll && (readings.data?.length ?? 0) > listed.length ? (
            <button type="button" className="quiet-link" onClick={() => setShowAll(true)}>
              Show all
            </button>
          ) : null}
        </details>
      ) : null}
    </div>
  );
}

/* Readings over time: the value itself for a "latest" metric, the running
   total for one that adds up. A dashed line marks the target when it's in
   view. Shape only; the numbers are beside it. */
function Sparkline({ readings, kind, target }: { readings: Reading[]; kind: MetricKind; target: number | null }) {
  let sum = 0;
  const points = readings.map((reading) => {
    sum += reading.value;
    return { t: new Date(reading.recorded_at ?? 0).getTime(), v: kind === "total" ? sum : reading.value };
  });
  const values = points.map((p) => p.v);
  if (target !== null) values.push(target);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const t0 = points[0]!.t;
  const t1 = points[points.length - 1]!.t;
  const W = 300;
  const H = 56;
  const x = (t: number) => (t1 === t0 ? W : ((t - t0) / (t1 - t0)) * W);
  const y = (v: number) => (hi === lo ? H / 2 : 4 + (1 - (v - lo) / (hi - lo)) * (H - 8));
  const path = points.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
  return (
    <svg className="plan-spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
      {target !== null ? <line className="plan-spark-target" x1="0" x2={W} y1={y(target)} y2={y(target)} /> : null}
      <path className="plan-spark-line" d={path} />
    </svg>
  );
}
