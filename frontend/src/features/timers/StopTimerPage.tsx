import { useEffect, useRef, useState, type FormEvent } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import { faStopwatch } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { LocalTimeNotice, useLocalTime } from "@/components/LocalTimeNotice";
import { useSessionMedia } from "@/components/SessionMedia";
import { NoteEditor } from "@/components/NoteEditor";
import { AllocationEditor } from "@/components/AllocationEditor";
import { ErrorState, Skeleton } from "@/components/states";
import { urls } from "@/app/links";
import { BackLink, useFinishForm } from "@/app/PageHistory";
import { useToast } from "@/app/toasts";
import { api, unwrap } from "@/api/client";
import { ApiError, errorMessage } from "@/api/errors";
import { useInvalidate } from "@/api/sync";
import type { Timer } from "@/api/types";
import { DeskHead, FieldErrors } from "@/features/contexts-tags/ui";
import type { AllocationWrite } from "@/lib/allocation";
import { elapsedSeconds, formatDurationWords, toDateTimeLocal } from "@/lib/format";
import { updateQueuedStart } from "@/lib/offlineQueue";
import { clearNoteDraft, holdNoteDraft, mergeNote, readNoteDraft, writeNoteDraft } from "@/lib/noteDrafts";
import { parseNumber } from "@/features/projects/plan";
import { ReadingField } from "@/features/projects/ReadingField";
import { useStopTimer, useTimers } from "./api";

/* Stop a timer: adjust start/end, write the note (a draft
   typed on the Timers page carries over), split the time across subprojects,
   then stop. The initial end time is when Stop was pressed. */
export default function StopTimerPage() {
  const { sessionId } = useParams();
  const location = useLocation();
  const requestedAt = useRef(typeof location.state?.stopRequestedAt === "number" ? location.state.stopRequestedAt : Date.now());
  const id = Number(sessionId);
  const timers = useTimers();
  const navigate = useNavigate();
  const toast = useToast();
  const found = timers.data?.find((t) => t.id === id);
  /* Stopping removes the timer from the list at once (optimistic), so once
     submitted, keep the form on the timer as it was and skip the "already
     stopped elsewhere" redirect. */
  const [stopping, setStopping] = useState<Timer | null>(null);
  const timer = stopping ?? found;

  useEffect(() => {
    if (timers.isSuccess && !timer) {
      toast.info("That timer has already stopped.");
      navigate(urls.timers(), { replace: true });
    }
  }, [timers.isSuccess, timer, navigate, toast]);

  if (timers.isPending || (timers.isSuccess && !timer)) {
    return (
      <section className="slab">
        <Skeleton lines={4} />
      </section>
    );
  }
  if (timers.isError || !timer) return <ErrorState error={timers.error} onRetry={() => void timers.refetch()} />;
  return <StopForm timer={timer} requestedAt={requestedAt.current} onSubmitting={() => setStopping(timer)} />;
}

function StopForm({ timer, requestedAt, onSubmitting }: { timer: Timer; requestedAt: number; onSubmitting: () => void }) {
  const finish = useFinishForm();
  const toast = useToast();
  const invalidate = useInvalidate();
  const stop = useStopTimer();
  const media = useSessionMedia(timer.uuid);

  const initialStart = toDateTimeLocal(timer.start);
  const [start, setStart] = useState(initialStart);
  const [end, setEnd] = useState(() => toDateTimeLocal(new Date(requestedAt)));
  const [endTouched, setEndTouched] = useState(false);
  /* Text typed on the Timers page that hasn't reached the server is on this
     device (lib/noteDrafts); it carries over, and edits here are kept the
     same way until the stop is recorded. */
  const [note, setNoteText] = useState(() => {
    const draft = readNoteDraft(timer.uuid);
    return draft ? mergeNote(timer.note ?? "", draft.base, draft.note) : (timer.note ?? "");
  });
  const setNote = (next: string) => {
    setNoteText(next);
    if (timer.uuid) writeNoteDraft({ uuid: timer.uuid, project: timer.project.name, note: next, base: timer.note ?? "" });
  };
  useEffect(() => (timer.uuid ? holdNoteDraft(timer.uuid) : undefined), [timer.uuid]);
  const [allocations, setAllocations] = useState<AllocationWrite[] | null>(null);
  const [reading, setReading] = useState("");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [busy, setBusy] = useState(false);
  /* Repeated (clocks went back) or skipped (forward) wall times need a choice
     or an error; an untouched start keeps the occurrence the timer began in. */
  const startTime = useLocalTime(start, timer.start);
  const endTime = useLocalTime(end);

  const items = timer.subproject_allocations.map((a) => ({ id: a.subproject_id, name: a.name, bp: a.allocation_bp }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (media.busy || busy) return;
    const startIso = startTime.instant;
    const endIso = endTouched ? endTime.instant : new Date(requestedAt).toISOString();
    const nextErrors: Record<string, string[]> = {};
    if (!startIso) nextErrors.start = [startTime.error ?? "Enter a valid date and time."];
    if (!endIso) nextErrors.end = [endTime.error ?? "Enter a valid date and time."];
    if (startIso && endIso && new Date(endIso) < new Date(startIso)) nextErrors.end = ["End time cannot be earlier than start time."];
    const readingNumber = parseNumber(reading);
    if (Number.isNaN(readingNumber)) nextErrors.reading = ["Enter a number, or leave it blank."];
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length) return;

    /* Choosing the other occurrence of a repeated start changes the instant
       without changing the field's text. */
    const startChanged = start !== initialStart || Math.floor(Date.parse(startIso!) / 1000) !== Math.floor(Date.parse(timer.start) / 1000);

    setBusy(true);
    onSubmitting();
    try {
      let current = timer;
      if (startChanged && timer.pending_sync && timer.uuid) {
        /* Not on the server yet: correct the queued start instead. */
        updateQueuedStart(timer.uuid, startIso!);
      } else if (startChanged) {
        /* The stop endpoint only takes the end; a corrected start is saved
           first, carrying the version forward. */
        current = await unwrap(
          api.PATCH("/api/v2/sessions/{session_id}", {
            params: { path: { session_id: timer.id }, header: { "If-Match": timer.version } },
            body: { start: startIso! },
          }),
        );
      }
      const result = await stop.mutateAsync({
        timer: current,
        note,
        ...(allocations ? { allocations } : {}),
        ...(readingNumber !== null ? { reading: readingNumber } : {}),
        end: endIso!,
      });
      clearNoteDraft(timer.uuid);
      if (media.pending && (result.pending_sync || !await media.save())) {
        toast.info("Stopped. Attachments remain on this device. Open the saved session to retry.");
        invalidate("sessions");
        finish(result.pending_sync ? urls.sessions() : urls.updateSession(result.id));
        return;
      }
      if (result.pending_sync) {
        toast.info("Stopped. Saved on this device; it syncs when Autumn is reachable.");
      } else if (result.celebration) {
        toast.success(result.celebration.message, { celebration: result.celebration.kind });
      } else {
        toast.success("Stopped timer");
      }
      invalidate("sessions");
      finish(urls.timers());
    } catch (error) {
      if (error instanceof ApiError && error.status === 400) {
        const details = (error.details ?? {}) as Record<string, string[] | string>;
        const mapped: Record<string, string[]> = {};
        for (const [key, value] of Object.entries(details)) {
          const target = ["start", "end", "note", "reading"].includes(key) ? key : "form";
          mapped[target] = [...(mapped[target] ?? []), ...(Array.isArray(value) ? value : [String(value)])];
        }
        setErrors(Object.keys(mapped).length ? mapped : { form: [error.message] });
      } else {
        toast.error(`Couldn't stop the timer: ${errorMessage(error)}`);
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <DeskHead title={timer.project.name} titleClass="text-red" />
      <form className="fields" onSubmit={submit} noValidate>
        {errors.form ? (
          <ul className="errorlist nonfield">
            {errors.form.map((message) => (
              <li key={message}>{message}</li>
            ))}
          </ul>
        ) : null}
        <section className="slab slab-pad" id={`timer-${timer.id}`}>
          <div className="project-top">
            <span className="project-name">{timer.project.name}</span>
          </div>
          {timer.subproject_allocations.length ? (
            <div className="project-subs">
              {timer.subproject_allocations.map((sub) => (
                <span className="sub-chip" key={sub.subproject_id}>
                  {sub.name}
                </span>
              ))}
            </div>
          ) : null}
          <p className="project-total">
            <span className="timer-duration">{formatDurationWords(elapsedSeconds(timer.start, endTime.instant ? Date.parse(endTime.instant) : requestedAt) / 60)}</span>{" "}
            <span className="muted">at the selected end time</span>
          </p>
        </section>
        <section className="slab slab-pad">
          <div className="two-up">
            <div className="field">
              <label htmlFor="id_start_time">Start time</label>
              <input id="id_start_time" type="datetime-local" step={1} className="half-width" value={start} onChange={(e) => setStart(e.target.value)} />
              <FieldErrors errors={errors.start?.filter((message) => message !== startTime.error)} />
              <LocalTimeNotice field={startTime} label="the start" />
            </div>
            <div className="field">
              <label htmlFor="id_end_time">End time</label>
              <input
                id="id_end_time"
                type="datetime-local"
                step={1}
                className="half-width"
                value={end}
                onChange={(e) => {
                  setEndTouched(true);
                  setEnd(e.target.value);
                }}
              />
              <FieldErrors errors={errors.end?.filter((message) => message !== endTime.error)} />
              {endTouched ? <LocalTimeNotice field={endTime} label="the end" /> : null}
            </div>
          </div>
          <NoteEditor id="id_note" value={note} onChange={setNote} placeholder="Session Note..." error={errors.note} />
          {media.editor}
          <ReadingField projectId={timer.project.id} value={reading} onChange={setReading} error={errors.reading?.[0]} />
          <AllocationEditor items={items} onChange={setAllocations} collapsible />
        </section>
        <div className="form-actions">
          <BackLink fallback={urls.timers()} />
          <button className="btn btn--stop btn--lg btn--spacer" type="submit" disabled={busy || media.busy}>
            <Icon icon={faStopwatch} /> Stop timer
          </button>
        </div>
      </form>
    </>
  );
}
