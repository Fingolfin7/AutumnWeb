import { FieldError } from "./Parts";
import { useProject } from "./api";
import { formatValue, withUnit } from "./plan";

/** The typed reading as a number: null when blank, NaN when it isn't one. */
export function readingValue(text: string): number | null {
  const trimmed = text.trim().replace(",", ".");
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

/* One optional box for the project's tracked number, beside a session's note:
   "Weight (kg)", with the last reading as a hint. Projects that don't track a
   number show nothing. */
export function ReadingField({
  projectId,
  value,
  onChange,
  error,
  id = "id_reading",
}: {
  projectId: number;
  value: string;
  onChange: (next: string) => void;
  error?: string;
  id?: string;
}) {
  const project = useProject(projectId).data;
  const metric = project?.metric;
  if (!metric) return null;
  const last = project.metric_summary?.current ?? null;
  const hint =
    metric.kind === "total"
      ? `Optional · adds to the total${last !== null ? ` of ${withUnit(last, metric.unit)}` : ""}`
      : `Optional${last !== null ? ` · last ${withUnit(last, metric.unit)}` : ""}`;
  return (
    <div className="field reading-field">
      <label htmlFor={id}>
        {metric.name}
        {metric.unit ? <span className="muted"> ({metric.unit})</span> : null}
      </label>
      <input
        id={id}
        type="text"
        inputMode="decimal"
        autoComplete="off"
        placeholder={last !== null && metric.kind === "latest" ? formatValue(last) : ""}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-describedby={`${id}_hint`}
      />
      <p className="reading-hint" id={`${id}_hint`}>
        {hint}
      </p>
      <FieldError message={error} />
    </div>
  );
}
