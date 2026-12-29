import "../styles/session-media.css";
import { useEffect, useRef, useState } from "react";
import { bootstrap } from "@/bootstrap";
import { api, fetchOk, unwrap } from "@/api/client";
import { errorMessage } from "@/api/errors";
import type { components } from "@/api/schema";
import { useInvalidate } from "@/api/sync";
import { csrfToken } from "@/lib/csrf";
import { drafts, type Draft } from "@/lib/mediaDrafts";
import { recordClip } from "@/lib/recordClip";

function permissions() {
  const { media, profile } = bootstrap();
  return { ...media, transcription: media?.transcription && profile.ai_features_enabled && profile.openai_key_configured };
}

export type Media = components["schemas"]["SessionMedia"];
const clock = (s: number) => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

function Preview({ draft, change }: { draft: Draft; change: (next?: Draft) => void }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const src = URL.createObjectURL(draft.file);
    setUrl(src);
    return () => URL.revokeObjectURL(src);
  }, [draft.file]);
  const flags = permissions();
  const audio = draft.file.type.startsWith("audio/");
  return <div className="media-draft">
    {audio ? <>
      <audio controls src={url} />
      {flags?.transcription && <select aria-label="Recording options" value={draft.mode}
        onChange={event => change({ ...draft, mode: event.target.value as Draft["mode"] })}>
        {flags.audio && <option value="store">Audio only</option>}
        {!flags.audio && <option value="store">Choose before saving…</option>}
        {flags.audio && <option value="both">Send to OpenAI · keep both</option>}
        <option value="text">Send to OpenAI · transcript only</option>
      </select>}
      {draft.mode !== "store" && <small>Saving sends this clip to OpenAI using your API key. Charges apply. The transcript is appended to your note.</small>}
      <a href={url} download="note.wav" className="quiet-link">Download clip</a>
    </> : <>
      <img src={url} alt="Image preview" />
      <input placeholder="Caption (optional)" aria-label="Image caption" maxLength={500} value={draft.caption}
        onChange={event => change({ ...draft, caption: event.target.value })}/>
    </>}
    <button className="quiet-link" type="button" onClick={() => change()}>Discard</button>
  </div>;
}

export function useSessionMedia(uuid?: string | null, existing: Media[] = []) {
  const flags = permissions();
  const key = bootstrap().user.id + ":" + uuid;
  const [items, setItems] = useState<Draft[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [remaining, setRemaining] = useState<number | null>(null);
  const stop = useRef<(() => void) | null>(null);
  const alive = useRef(false);
  const invalidate = useInvalidate();
  const enabled = !!(flags?.images || flags?.audio || flags?.transcription);
  const [loading, setLoading] = useState(enabled);
  const storageError = () => setError("Device storage unavailable. Keep this page open or download the clip.");
  useEffect(() => {
    let current = true;
    alive.current = true;
    if (uuid && (enabled || typeof indexedDB !== "undefined")) void drafts(key).then(rows => {
      if (current) setItems(rows);
    }, storageError)
      .finally(() => setLoading(false));
    return () => { current = false; alive.current = false; stop.current?.(); };
  }, [key, uuid, enabled]);
  const replace = (next: Draft[]) => {
    setItems(next);
    return drafts(key, next).catch(storageError);
  };
  const add = (file: Blob) => {
    if (!file.size || file.size > 8388608) return setError("Choose a file up to 8 MiB.");
    setError("");
    void replace([...items, { id: crypto.randomUUID(), file, caption: "", mode: "store" }]);
  };
  const record = async () => {
    setRemaining(120);
    try {
      stop.current = await recordClip(setRemaining, clip => {
        stop.current = null;
        setRemaining(null);
        if (clip) add(clip);
        else setError("No sound captured. Try recording again.");
      });
      if (!alive.current) stop.current();
    } catch {
      setRemaining(null);
      setError("Microphone unavailable. Check site permissions and use HTTPS or localhost.");
    }
  };
  const save = async () => {
    if (!items.length) return true;
    setSaving(true);
    let pending = items;
    try {
      for (const draft of items) {
        if (draft.mode !== "store" && !window.confirm("Send this clip to OpenAI using your API key and append the transcript? Charges apply.")) return false;
        const body = new FormData();
        body.set("request_id", draft.id);
        body.set("file", draft.file, "attachment");
        body.set("caption", draft.caption);
        body.set("mode", draft.mode);
        await fetchOk("/api/v2/sessions/" + uuid + "/media/", { method: "POST", body,
          headers: { "X-CSRFToken": csrfToken() } });
        pending = pending.slice(1);
        await replace(pending);
      }
      setError("");
      return true;
    } catch (e) {
      setError(errorMessage(e) + " Review the remaining attachments and retry.");
      return false;
    } finally {
      invalidate("sessions");
      setSaving(false);
    }
  };
  const blocked = items.some(d => d.file.type.startsWith("audio/")
    ? (d.mode !== "text" && !flags.audio) || (d.mode !== "store" && !flags.transcription) : !flags.images);
  const busy = (loading && !!uuid) || saving || remaining !== null || blocked;
  const full = items.length + existing.length >= 8;
  const editor = uuid && (enabled || items.length > 0) ? <fieldset className="media-editor" disabled={saving || loading}>
    <legend className="field-label">Attachments</legend>
    {remaining !== null ? <button className="btn btn--stop" type="button" onClick={() => stop.current?.()}>
      Stop recording · {clock(remaining)} left
    </button> : <>
      {items.map(draft => <Preview key={draft.id} draft={draft} change={next =>
        void replace(items.flatMap(row => row !== draft ? [row] : next ? [next] : []))} />)}
      {!full && flags?.images && <label className="btn btn--quiet">Add image
        <input type="file" accept="image/png,image/jpeg,image/webp" onChange={event => {
          const file = event.target.files?.[0];
          if (file) add(file);
          event.target.value = "";
        }} />
      </label>}
      {!full && (flags?.audio || flags?.transcription) &&
        <button type="button" className="btn btn--quiet" onClick={record}>Record · 2 min max</button>}
      {blocked && <small>Storage disabled. Choose transcript only if available, or discard the draft before saving.</small>}
      {items.length > 0 && <small>{saving ? "Saving attachments…" : "Draft on this device. Save to attach."}</small>}
    </>}
    {error && <p role="alert">{error}</p>}
  </fieldset> : null;
  return { editor, save, busy, pending: !!items.length };
}

function Saved({ item, edit, refresh }: { item: Media; edit: boolean; refresh?: () => void }) {
  const path = "/api/v2/session-media/" + item.id + "/file/";
  const dialog = useRef<HTMLDialogElement>(null);
  const player = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const invalidate = useInvalidate();
  async function act(action: "remove" | "both" | "text") {
    if (!confirm(action === "remove" ? "Delete this attachment now?" :
      "Send this clip to OpenAI using your API key? Charges apply. Append the transcript" +
      (action === "text" ? " and delete the audio on success?" : " and keep the audio?"))) return;
    setBusy(true);
    try {
      const params = { path: { media_id: item.id } };
      if (action === "remove") await unwrap(api.DELETE("/api/v2/session-media/{media_id}/", { params }));
      else await unwrap(api.POST("/api/v2/session-media/{media_id}/", { params, body: { keep_audio: action === "both" } }));
      invalidate("sessions");
      refresh?.();
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }
  const [view, setView] = useState(false);
  return <figure>
    {item.duration_ms ? <>
      <audio ref={player} hidden={!playing} controls preload="none" />
      {!playing && <button className="btn btn--quiet" type="button" onClick={() => {
        const audio = player.current!;
        audio.src = path;
        setPlaying(true);
        void audio.play().catch(() => setError("Could not play clip."));
      }}>▶ Play {clock(Math.ceil(item.duration_ms / 1000))}</button>}
      {item.transcribed && <small>Transcribed</small>}
      {edit && !item.transcribed && permissions()?.transcription && <>
        <button type="button" disabled={busy} className="quiet-link" onClick={() => act("both")}>Transcribe · keep both</button>
        <button type="button" disabled={busy} className="quiet-link" onClick={() => act("text")}>Transcript only</button>
      </>}
    </> : <>
      <button type="button" className="media-thumb" onClick={() => { setView(true); dialog.current?.showModal(); }}>
        <img loading="lazy" src={path + "?thumb=1"} alt={item.caption || "View image"} />
      </button>
      <dialog ref={dialog} onClose={() => setView(false)} aria-label="Image viewer">
        <button className="btn" type="button" onClick={() => dialog.current?.close()}>Close</button>
        {view && <img src={path} alt={item.caption || "Session image"} />}
        {item.caption}
      </dialog>
    </>}
    {item.caption && <figcaption>{item.caption}</figcaption>}
    {edit && <button disabled={busy} type="button" className="quiet-link" onClick={() => act("remove")}>Remove</button>}
    {error && <small role="alert">{error}</small>}
  </figure>;
}

export function Attachments({ media, edit = false, refresh }: { media?: Media[]; edit?: boolean; refresh?: () => void }) {
  return media?.length ? <div className="session-media">{media.map(item =>
    <Saved key={item.id} item={item} edit={edit} refresh={refresh} />)}</div> : null;
}
