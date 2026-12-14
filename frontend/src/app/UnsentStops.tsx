import { useState, useSyncExternalStore } from "react";
import { faCopy, faPlus, faTimes } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { api, unwrap } from "@/api/client";
import { errorMessage } from "@/api/errors";
import { useInvalidate } from "@/api/sync";
import { forgetUnsentStop, joinUnsentNote, subscribeUnsentStops, unsentStops, type UnsentStop } from "@/lib/unsentStops";
import { useToast } from "./toasts";

/* Add a kept stop's note and reading to its session. The note joins the
   session's own (never replaces it). The reading goes on the session when it
   has none, else it is logged on the project at the session's end. */
export async function recoverUnsentStop(item: UnsentStop): Promise<void> {
  if (item.sessionId === null) throw new Error("That session no longer exists. Copy the note instead.");
  const session = await unwrap(api.GET("/api/v2/sessions/{session_id}", { params: { path: { session_id: item.sessionId } } }));
  const body: { note?: string; reading?: number } = {};
  if (item.note) {
    const joined = joinUnsentNote(session.note ?? "", item.note);
    if (joined !== (session.note ?? "")) body.note = joined;
  }
  const separateReading = item.reading !== undefined && session.reading && session.reading.value !== item.reading;
  if (item.reading !== undefined && !session.reading) body.reading = item.reading;
  if (Object.keys(body).length) {
    await unwrap(
      api.PATCH("/api/v2/sessions/{session_id}", {
        params: { path: { session_id: session.id }, header: { "If-Match": session.version } },
        body,
      }),
    );
  }
  if (separateReading && session.end) {
    await unwrap(
      api.POST("/api/v2/projects/{project_id}/readings/", {
        params: { path: { project_id: session.project.id } },
        body: { value: item.reading!, recorded_at: session.end, note: "From a stop that didn't save" },
      }),
    );
  }
}

/* Notes and readings from stops the server didn't save (stopped or deleted
   elsewhere, or refused), kept on this device until the user deals with them. */
export function UnsentStops() {
  const items = useSyncExternalStore(subscribeUnsentStops, unsentStops);
  const toast = useToast();
  const invalidate = useInvalidate();
  const [busy, setBusy] = useState<string | null>(null);
  if (!items.length) return null;

  const add = async (item: UnsentStop) => {
    setBusy(item.key);
    try {
      await recoverUnsentStop(item);
      forgetUnsentStop(item.key);
      invalidate("sessions", "projects", "timers");
      toast.success(`Added to the ${item.project} session.`);
    } catch (error) {
      toast.error(`Couldn't add it: ${errorMessage(error)}`);
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="slab slab-pad unsent-stops" aria-label="Unsaved from stopped timers">
      <p className="stat-label">Not saved yet</p>
      <ul className="unsent-list">
        {items.map((item) => (
          <li key={item.key} className="unsent-item">
            <p>
              <strong>{item.project}</strong> <span className="muted">· {item.reason}</span>
            </p>
            {item.note ? <blockquote className="unsent-note">{item.note}</blockquote> : null}
            {item.reading !== undefined ? <p className="muted">Reading {item.reading}</p> : null}
            <div className="unsent-actions">
              {item.sessionId !== null ? (
                <button type="button" className="btn btn--ghost" disabled={busy === item.key} onClick={() => void add(item)}>
                  <Icon icon={faPlus} /> Add to the session
                </button>
              ) : null}
              {item.note ? (
                <button type="button" className="btn btn--ghost" onClick={() => void navigator.clipboard?.writeText(item.note!)}>
                  <Icon icon={faCopy} /> Copy note
                </button>
              ) : null}
              <button
                type="button"
                className="btn btn--ghost"
                onClick={() => {
                  if (window.confirm("Discard this? It isn't saved anywhere else.")) forgetUnsentStop(item.key);
                }}
              >
                <Icon icon={faTimes} /> Discard
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
