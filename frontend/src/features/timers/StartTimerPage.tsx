import { useEffect, useState, type CSSProperties, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { LocalTimeNotice, useLocalTime } from "@/components/LocalTimeNotice";
import { isAppPath, urls } from "@/app/links";
import { BackLink, useFinishForm } from "@/app/PageHistory";
import { useToast } from "@/app/toasts";
import { errorMessage } from "@/api/errors";
import { bootstrap } from "@/bootstrap";
import { parseInstant } from "@/lib/format";
import { formatInstant } from "@/features/notifications/dates";
import { LastSessionNote } from "@/features/sessions/LastSessionNote";
import { useStartTimer, type StartTimerInput } from "./api";
import { minutesOf, planReminders, type DurationUnit, type ReminderMode } from "./reminderPlan";
import { BrowserPush } from "@/features/notifications/BrowserPush";
import { ProjectFields, useProjectPick, type ProjectPick } from "./ProjectPick";
import { LogSessionForm, type LogPrefill } from "./LogSessionForm";

const PRESETS: Record<DurationUnit, { value: number; label: string }[]> = {
  minutes: [15, 25, 30, 45, 60].map((value) => ({ value, label: `${value}m` })),
  hours: [1, 2, 3, 4].map((value) => ({ value, label: `${value}h` })),
};

const MODES: { value: ReminderMode; label: string }[] = [
  { value: "none", label: "None" },
  { value: "after", label: "Once after" },
  { value: "interval", label: "Every" },
  { value: "at", label: "At" },
];

/* The longest the server accepts, in minutes: 7 days until the auto-stop,
   365 until a reminder. */
const MAX_STOP = 10_080;
const MAX_REMINDER = 525_600;
const maxAmount = (minutes: number, unit: DurationUnit) => (unit === "hours" ? minutes / 60 : minutes);

/* Out of range plans nothing; the input's own min and max block the submit. */
const amountOrNull = (value: string, max: number) => {
  const n = Number(value);
  return n > 0 && n <= max ? n : null;
};

/* ?start=&end= (ISO instants) open Log past on that stretch; ?next= (an app
   path, nothing else) is where saving or Back returns to. An unreadable or
   backwards pair is ignored, leaving the usual "an hour, just now". */
function readLogPrefill(params: URLSearchParams): LogPrefill | null {
  const start = params.get("start");
  const end = params.get("end");
  const from = parseInstant(start);
  const until = parseInstant(end);
  if (!start || !end || !from || !until || until.getTime() <= from.getTime()) return null;
  const next = params.get("next");
  return { start, end, next: next && isAppPath(next) ? next : null };
}

/* New timer or, with ?mode=log, a session that already happened. Both modes
   share the project choice and its ?project_id=&subproject_id= prefill. */
export default function StartTimerPage() {
  const [params, setParams] = useSearchParams();
  const logMode = params.get("mode") === "log";
  const pick = useProjectPick(params);
  const [prefill] = useState(() => readLogPrefill(params));
  const autoFocus = !params.get("project_id");
  const setMode = (log: boolean) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (log) next.set("mode", "log");
        else next.delete("mode");
        return next;
      },
      { replace: true },
    );

  return (
    <>
      <div className="desk-head">
        <div>
          <h1 className="page-title">{logMode ? "Log past session" : "New timer"}</h1>
        </div>
        <div className="range-tabs" role="tablist" aria-label="Timer or past session">
          {[
            { log: false, label: "Start now" },
            { log: true, label: "Log past" },
          ].map((option) => (
            <button
              key={option.label}
              type="button"
              role="tab"
              className={`range-tab${logMode === option.log ? " is-active" : ""}`}
              aria-selected={logMode === option.log}
              onClick={() => setMode(option.log)}
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>
      {logMode ? <LogSessionForm pick={pick} autoFocus={autoFocus} prefill={prefill} /> : <StartForm pick={pick} autoFocus={autoFocus} />}
    </>
  );
}

function StartForm({ pick, autoFocus }: { pick: ProjectPick; autoFocus: boolean }) {
  const finish = useFinishForm();
  const toast = useToast();
  const start = useStartTimer();
  const { project, chosen } = pick;

  const [autoStop, setAutoStop] = useState(false);
  const [stopAmount, setStopAmount] = useState("");
  const [stopUnit, setStopUnit] = useState<DurationUnit>("minutes");
  const [presetActive, setPresetActive] = useState(false);

  const [mode, setMode] = useState<ReminderMode>("none");
  const [afterAmount, setAfterAmount] = useState("");
  const [afterUnit, setAfterUnit] = useState<DurationUnit>("minutes");
  const [intervalAmount, setIntervalAmount] = useState("");
  const [intervalUnit, setIntervalUnit] = useState<DurationUnit>("minutes");
  const [at, setAt] = useState("");
  const [message, setMessage] = useState("");
  const [notifyOnAutoStop, setNotifyOnAutoStop] = useState(false);
  const [now, setNow] = useState(() => new Date());
  const atTime = useLocalTime(at);

  /* The rail's "now" moves on; refresh it every 30 s. */
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30_000);
    return () => window.clearInterval(id);
  }, []);

  const stopAfter = autoStop ? { amount: amountOrNull(stopAmount, maxAmount(MAX_STOP, stopUnit)), unit: stopUnit } : null;
  const plan = planReminders(
    {
      mode,
      stopAfter,
      after: { amount: amountOrNull(afterAmount, maxAmount(MAX_REMINDER, afterUnit)), unit: afterUnit },
      interval: { amount: amountOrNull(intervalAmount, maxAmount(MAX_REMINDER, intervalUnit)), unit: intervalUnit },
      at: atTime.instant ?? "",
    },
    now,
  );

  const stopMinutes = minutesOf(stopAfter);
  const summary = project ? `${project.name}${stopAmount && autoStop ? ` - stops after ${stopAmount} ${stopUnit}` : ""}` : "No project selected";

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!project) return;
    let reminder: StartTimerInput["reminder"];
    if (mode === "after" || mode === "interval") {
      const unit = mode === "after" ? afterUnit : intervalUnit;
      const amount = amountOrNull(mode === "after" ? afterAmount : intervalAmount, maxAmount(MAX_REMINDER, unit));
      if (amount === null) {
        toast.error("Enter how long until the reminder.");
        return;
      }
      reminder = { mode, amount, unit, message };
    } else if (mode === "at") {
      const iso = atTime.instant;
      if (!iso) {
        toast.error(atTime.error ?? "Choose a date and time for the reminder.");
        return;
      }
      reminder = { mode, at: iso, message };
    }
    /* mutateAsync, because mutate's own callbacks are dropped once this page
       closes. */
    start
      .mutateAsync({
        project_id: project.id,
        subproject_ids: chosen.map((s) => s.id),
        ...(stopMinutes ? { stop_after_minutes: stopMinutes } : {}),
        ...(notifyOnAutoStop ? { notify_on_auto_stop: true } : {}),
        ...(reminder ? { reminder } : {}),
        optimistic: { projectName: project.name, subprojects: chosen.map((s) => ({ id: s.id, name: s.name })) },
      })
      .then(() => toast.success("Started timer"))
      .catch((error) => toast.error(`Couldn't start the timer: ${errorMessage(error)}`));
    /* Optimistic: the new card is already on the Timers page. */
    finish(urls.timers());
  };

  const zone = bootstrap().profile.timezone || "UTC";

  return (
    <form className="fields desk" onSubmit={submit}>
      <div className="desk-main">
        <ProjectFields pick={pick} autoFocus={autoFocus} />
        {project ? <LastSessionNote projectId={project.id} /> : null}

        <section className="slab slab-pad">
          <label className="check-row">
            <input
              type="checkbox"
              id="auto-stop-enabled"
              checked={autoStop}
              onChange={(event) => {
                setAutoStop(event.target.checked);
                if (!event.target.checked) {
                  setStopAmount("");
                  setPresetActive(false);
                }
              }}
            />
            <span>Stop this timer automatically</span>
          </label>
          <div className="preset-row" role="group" aria-label="Stop after presets">
            {PRESETS[stopUnit].map((preset) => (
              <button
                key={preset.label}
                type="button"
                className={`timer-preset-button${autoStop && presetActive && stopAmount === String(preset.value) ? " is-active" : ""}`}
                disabled={!autoStop}
                onClick={() => {
                  setPresetActive(true);
                  setStopAmount(String(preset.value));
                }}
              >
                {preset.label}
              </button>
            ))}
          </div>
          <div className="two-up u-mt-4">
            <div className="field">
              <label htmlFor="stop-after-amount">Duration</label>
              <input
                type="number"
                id="stop-after-amount"
                min={1}
                max={maxAmount(MAX_STOP, stopUnit)}
                step={1}
                inputMode="numeric"
                placeholder="No limit"
                disabled={!autoStop}
                value={stopAmount}
                onChange={(event) => {
                  setPresetActive(false);
                  setStopAmount(event.target.value);
                }}
              />
            </div>
            <div className="field">
              <label htmlFor="stop-after-unit">Unit</label>
              <select
                id="stop-after-unit"
                disabled={!autoStop}
                value={stopUnit}
                onChange={(event) => {
                  const unit = event.target.value as DurationUnit;
                  setStopUnit(unit);
                  if (presetActive) setStopAmount(String(PRESETS[unit][0]!.value));
                }}
              >
                <option value="minutes">Minutes</option>
                <option value="hours">Hours</option>
              </select>
            </div>
          </div>
        </section>
      </div>

      <div className="desk-side">
        <section className="slab slab-pad rm-block" data-mode={mode}>
          <fieldset className="rm-fieldset">
            <legend className="field-label rm-legend">Reminder</legend>
            <div className="rm-modes" role="radiogroup" aria-label="Reminder timing">
              {MODES.map((option) => (
                <label className="rm-mode" key={option.value}>
                  <input type="radio" name="reminder_mode" value={option.value} checked={mode === option.value} onChange={() => setMode(option.value)} />
                  <span className="rm-mode-face">
                    <span className="rm-mode-name">{option.label}</span>
                  </span>
                </label>
              ))}
            </div>

            {mode === "after" ? (
              <div>
                <AmountUnit label="Notify me once after" id="reminder" amount={afterAmount} unit={afterUnit} onAmount={setAfterAmount} onUnit={setAfterUnit} />
              </div>
            ) : null}
            {mode === "interval" ? (
              <div>
                <AmountUnit label="Notify me every" id="interval" amount={intervalAmount} unit={intervalUnit} onAmount={setIntervalAmount} onUnit={setIntervalUnit} />
              </div>
            ) : null}
            {mode === "at" ? (
              <div>
                <div className="field">
                  <label htmlFor="reminder-at">Date and time</label>
                  <input type="datetime-local" id="reminder-at" step={60} value={at} onChange={(event) => setAt(event.target.value)} aria-describedby="reminder-timezone" />
                  <LocalTimeNotice field={atTime} label="the reminder" />
                </div>
                <p className="rm-note" id="reminder-timezone">
                  {atTime.instant ? `${formatInstant(atTime.instant, zone)}, ${zone} (profile timezone)` : `Your profile timezone: ${zone}`}
                </p>
              </div>
            ) : null}

            <figure className="rm-rail" aria-labelledby="rm-rail-title">
              <figcaption className="rm-rail-cap">
                <span className="rm-rail-title" id="rm-rail-title">
                  When this fires
                </span>
                <span className="rm-rail-count mono">{plan.count}</span>
              </figcaption>
              <div className="rm-rail-track">
                <span className="rm-rail-now" aria-hidden="true" />
                {plan.stopAt ? <span className="rm-rail-stop" aria-hidden="true" /> : null}
                {plan.ticks.map((tick) => (
                  <span
                    key={tick.at.getTime()}
                    className={`rm-tick${tick.beyondStop ? " is-void" : tick.next ? " is-next" : ""}`}
                    style={{ "--x": `${tick.x}%` } as CSSProperties}
                  >
                    <span className="sr-only">
                      Reminder at {tick.at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                      {tick.beyondStop ? "; after the timer stops" : ""}
                    </span>
                  </span>
                ))}
              </div>
              <div className="rm-rail-axis" aria-hidden="true">
                <span className="mono">now {now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                <span className="mono">
                  {plan.stopAt ? `stops ${plan.stopAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : "open-ended"}
                </span>
              </div>
              <p className="rm-plan" role="status">
                {plan.sentence}
              </p>
              {plan.warning ? <p className="rm-warn">{plan.warning}</p> : null}
            </figure>

            <div className="field rm-message-field">
              <label htmlFor="reminder-message">Message</label>
              <input
                type="text"
                id="reminder-message"
                maxLength={240}
                placeholder="Time to check in"
                aria-describedby="reminder-message-help"
                value={message}
                onChange={(event) => setMessage(event.target.value)}
              />
              <p className="rm-note" id="reminder-message-help">
                Use <span className="mono">{"{project}"}</span> and <span className="mono">{"{elapsed}"}</span> to include live timer details.
              </p>
            </div>
            <label className="check-row">
              <input type="checkbox" checked={notifyOnAutoStop} onChange={(event) => setNotifyOnAutoStop(event.target.checked)} />
              <span>Notify me when this timer auto-stops</span>
            </label>
            <BrowserPush />
          </fieldset>
        </section>
        <div className="form-actions">
          <BackLink fallback={urls.timers()} />
          <span className="start-summary">{summary}</span>
          <button type="submit" id="start-timer" className="btn btn--primary btn--lg btn--spacer" disabled={!project || start.isPending}>
            <span className="hourglass-icon" aria-hidden="true" /> Start timer
          </button>
        </div>
      </div>
    </form>
  );
}

function AmountUnit({
  label,
  id,
  amount,
  unit,
  onAmount,
  onUnit,
}: {
  label: string;
  id: string;
  amount: string;
  unit: DurationUnit;
  onAmount: (value: string) => void;
  onUnit: (value: DurationUnit) => void;
}) {
  return (
    <div className="two-up">
      <div className="field">
        <label htmlFor={`${id}-amount`}>{label}</label>
        <input type="number" id={`${id}-amount`} min={1} max={maxAmount(MAX_REMINDER, unit)} step={1} inputMode="numeric" value={amount} onChange={(event) => onAmount(event.target.value)} />
      </div>
      <div className="field">
        <label htmlFor={`${id}-unit`}>Unit</label>
        <select id={`${id}-unit`} value={unit} onChange={(event) => onUnit(event.target.value as DurationUnit)}>
          <option value="minutes">Minutes</option>
          <option value="hours">Hours</option>
        </select>
      </div>
    </div>
  );
}
