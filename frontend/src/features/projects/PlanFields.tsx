import { FieldError } from "./Parts";
import type { MetricKind, PlanValues } from "./plan";

const KINDS: { value: MetricKind; name: string; hint: string }[] = [
  { value: "latest", name: "Latest reading", hint: "weight, rating, level" },
  { value: "total", name: "Adds up", hint: "words, pages, km" },
];

/* Deadline, time budget and one tracked number. Every part is optional; the
   metric's details only show once it's switched on. */
export function PlanFields({
  values,
  onChange,
  errors,
}: {
  values: PlanValues;
  onChange: (next: PlanValues) => void;
  errors: Record<string, string | undefined>;
}) {
  const set = <K extends keyof PlanValues>(key: K, value: PlanValues[K]) => onChange({ ...values, [key]: value });
  return (
    <div className="plan-fields">
      <div className="two-up">
        <div className="field">
          <label htmlFor="id_due_date">Due date</label>
          <input id="id_due_date" type="date" value={values.due_date} onChange={(e) => set("due_date", e.target.value)} />
          <FieldError message={errors.due_date} />
        </div>
        <div className="field">
          <label htmlFor="id_estimate">Time budget (hours)</label>
          <input
            id="id_estimate"
            type="text"
            inputMode="decimal"
            placeholder="e.g. 40"
            value={values.estimate_hours}
            onChange={(e) => set("estimate_hours", e.target.value)}
          />
          <FieldError message={errors.estimate_minutes} />
        </div>
      </div>

      <label className="check-row">
        <input type="checkbox" checked={values.metric_on} onChange={(e) => set("metric_on", e.target.checked)} />
        Track a number for this project
      </label>

      {values.metric_on ? (
        <div className="plan-metric">
          <div className="two-up">
            <div className="field">
              <label htmlFor="id_metric_name">Name</label>
              <input id="id_metric_name" type="text" maxLength={64} placeholder="Weight" value={values.metric_name} onChange={(e) => set("metric_name", e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="id_metric_unit">Unit</label>
              <input id="id_metric_unit" type="text" maxLength={32} placeholder="kg" value={values.metric_unit} onChange={(e) => set("metric_unit", e.target.value)} />
            </div>
          </div>
          <div className="rm-modes plan-kinds" role="radiogroup" aria-label="How readings count">
            {KINDS.map((kind) => (
              <label className="rm-mode" key={kind.value}>
                <input type="radio" name="metric_kind" value={kind.value} checked={values.metric_kind === kind.value} onChange={() => set("metric_kind", kind.value)} />
                <span className="rm-mode-face">
                  <span className="rm-mode-name">{kind.name}</span>
                  <span className="plan-kind-hint">{kind.hint}</span>
                </span>
              </label>
            ))}
          </div>
          <div className="two-up">
            {values.metric_kind === "latest" ? (
              <div className="field">
                <label htmlFor="id_metric_start">Starting value</label>
                <input
                  id="id_metric_start"
                  type="text"
                  inputMode="decimal"
                  placeholder="optional"
                  value={values.metric_start}
                  onChange={(e) => set("metric_start", e.target.value)}
                />
              </div>
            ) : null}
            <div className="field">
              <label htmlFor="id_metric_target">Target</label>
              <input
                id="id_metric_target"
                type="text"
                inputMode="decimal"
                placeholder="optional"
                value={values.metric_target}
                onChange={(e) => set("metric_target", e.target.value)}
              />
            </div>
          </div>
          <FieldError message={errors.metric} />
        </div>
      ) : null}
    </div>
  );
}
