import "../styles/session-media.css";
import { faDownload, faImage, faMicrophone, faPlay, faStop, faTrash } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "./Icon";
import { useEffect, useRef, useState, type ClipboardEvent } from "react";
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
  const reason = !media?.transcription || !profile.ai_features_enabled
    ? "Transcription is turned off for this account."
    : !profile.openai_key_configured ? "Add an OpenAI API key in Settings → AI to transcribe." : "";
  return { ...media, transcription: !reason, reason };
}

export type Media = components["schemas"]["SessionMedia"];
const imageTypes = ["image/png", "image/jpeg", "image/webp"];
const maxAttachments = 8;
const clock = (s: number) => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

function LiveWaveform({ peaks }: { peaks: number[] }) {
  const bars = peaks.map((peak, i) => {
    const height = Math.max(0.5, peak * 17);
    return `M${2 + i * 4} ${18 - height}v${height * 2}`;
  });
  return <svg className="live-waveform" viewBox="0 0 288 36" preserveAspectRatio="none" aria-hidden="true">
    <path d={bars.join(" ")} stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
  </svg>;
}

// Keep the caption in the gallery, on the roomier side of the focused image.
function placeCaption(button: HTMLButtonElement) {
  const gallery = button.offsetParent;
  const caption = button.parentElement?.querySelector("figcaption");
  if (!gallery || !caption) return;
  const right = button.offsetLeft + button.offsetWidth;
  const useRight = gallery.clientWidth - right >= button.offsetLeft;
  caption.style.left = useRight ? right + 10 + "px" : "auto";
  caption.style.right = useRight ? "auto" : gallery.clientWidth - button.offsetLeft + 10 + "px";
  caption.style.top = button.offsetTop + "px";
}

function RecordingOptions({ draft, change }: { draft: Draft; change: (next: Draft) => void }) {
  const flags = permissions();
  const choices = [
    { mode: "store", label: "Audio only", disabled: !flags.audio },
    { mode: "both", label: "Audio + transcript", disabled: !flags.audio || !flags.transcription },
    { mode: "text", label: "Transcript only", disabled: !flags.transcription },
  ] as const;
  return <>
    <fieldset className="recording-options" aria-describedby={draft.id + "-hint"}>
      <legend className="sr-only">Recording options</legend>
      {choices.map(({ mode, label, disabled }) =>
        <label key={mode}>
          <input type="radio" name={"clip-" + draft.id} value={mode} disabled={disabled}
            checked={!disabled && draft.mode === mode} onChange={() => change({ ...draft, mode })} />
          <span>{label}</span>
        </label>
      )}
    </fieldset>
    <small id={draft.id + "-hint"}>
      {flags.reason || (draft.mode === "store"
        ? "Keep the recording. You can transcribe it later."
        : "After confirmation, OpenAI will transcribe this clip using your API key. Charges apply. " +
          (draft.mode === "text" ? "Keep only the appended text after success." : "Keep the audio and append the text to your note."))}
    </small>
  </>;
}

function Preview({ draft, change }: { draft: Draft; change: (next?: Draft) => void }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const src = URL.createObjectURL(draft.file);
    setUrl(src);
    return () => URL.revokeObjectURL(src);
  }, [draft.file]);
  const audio = draft.file.type.startsWith("audio/");
  if (audio) return <div className="media-draft clip-review">
    <div className="clip-controls">
      <audio controls src={url} />
      <a href={url} download="note.wav" className="quiet-link"><Icon icon={faDownload} /> Download clip</a>
      <button className="quiet-link" type="button" onClick={() => change()}><Icon icon={faTrash} /> Discard</button>
    </div>
    <RecordingOptions draft={draft} change={change} />
  </div>;
  return <div className="media-draft">
      <img src={url} alt="Image preview" />
      <input placeholder="Caption (optional)" aria-label="Image caption" maxLength={500} value={draft.caption}
        onChange={event => change({ ...draft, caption: event.target.value })}/>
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
  const [peaks, setPeaks] = useState<number[]>([]);
  const [requesting, setRequesting] = useState(false);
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
  const slots = maxAttachments - existing.length - items.length;
  const add = (...files: Blob[]) => {
    if (files.length > slots) return setError("A session can have up to 8 attachments.");
    if (files.some(file => !file.size || file.size > 8388608)) return setError("Choose a file up to 8 MiB.");
    setError("");
    const additions = files.map((file): Draft => ({ id: crypto.randomUUID(), file, caption: "", mode: "store" }));
    void replace([...items, ...additions]);
  };
  const onPaste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const data = event.clipboardData;
    // Rich text can include a screenshot of the selection. Let the textarea paste the text.
    if (!uuid || !flags.images || !data.files.length || data.getData("text/plain")) return;
    const images = Array.from(data.files).filter(file => file.type.startsWith("image/"));
    if (!images.length) return;
    event.preventDefault();
    if (saving || loading || requesting || remaining !== null) {
      return setError("Wait for the attachment editor to be ready, then paste again.");
    }
    if (images.some(file => !imageTypes.includes(file.type))) {
      return setError("Paste a PNG, JPEG or WebP image.");
    }
    add(...images);
  };
  const record = async () => {
    setRequesting(true);
    setPeaks(Array(72).fill(0));
    setError("");
    try {
      stop.current = await recordClip(setRemaining, clip => {
        stop.current = null;
        setRemaining(null);
        if (clip) add(clip);
        else setError("No sound captured. Try recording again.");
      }, next => setPeaks(previous => [...previous.slice(next.length), ...next]));
      if (!alive.current) stop.current();
    } catch {
      setRemaining(null);
      setError("Microphone unavailable. Check site permissions and use HTTPS or localhost.");
    } finally {
      setRequesting(false);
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
  const busy = (loading && !!uuid) || saving || requesting || remaining !== null || blocked;
  const full = slots <= 0;
  const editor = uuid && (enabled || flags.storage_unavailable || items.length > 0) ? <fieldset className="media-editor" disabled={saving || loading}>
    <legend className="sr-only">Attachments</legend>
    {requesting ? <span role="status">Waiting for microphone access…</span> : remaining !== null ?
      <div className="live-recording">
        <button className="btn btn--stop" type="button" onClick={() => stop.current?.()}>
          <Icon icon={faStop} /> Stop recording
        </button>
        <LiveWaveform peaks={peaks} />
        <span className="live-countdown" role="timer">{clock(remaining)} left</span>
      </div> : <>
      {!!items.length && <div className="media-drafts">
        {items.map(draft => <Preview key={draft.id} draft={draft} change={next =>
          void replace(items.flatMap(row => row !== draft ? [row] : next ? [next] : []))} />)}
      </div>}
      {!full && flags?.images && <label className="media-action">
        <Icon icon={faImage} /> Add image
        <input type="file" accept={imageTypes.join(",")} onChange={event => {
          const file = event.target.files?.[0];
          if (file) add(file);
          event.target.value = "";
        }} />
      </label>}
      {!full && (flags?.audio || flags?.transcription) &&
        <button type="button" className="media-action" onClick={record}>
          <Icon icon={faMicrophone} /> Record <span className="media-limit">2 min max</span>
        </button>}
      {flags.storage_unavailable && <small role="status">
        Private storage isn't configured. Images and audio can't be saved.{flags.transcription && " You can still record for transcription."}
      </small>}
      {blocked && <small>Storage disabled. Choose transcript only if available, or discard the draft before saving.</small>}
      {items.length > 0 && <small>{saving ? "Saving attachments…" : "Draft on this device. Save to attach."}</small>}
    </>}
    {error && <p role="alert">{error}</p>}
  </fieldset> : null;
  return { editor, save, busy, pending: !!items.length, onPaste };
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
  return <figure className={item.duration_ms ? "media-clip" : "media-photo"}>
    {item.duration_ms ? <>
      <audio ref={player} hidden={!playing} controls preload="none" />
      {!playing && <button className="media-play" type="button" onClick={() => {
        const audio = player.current!;
        audio.src = path;
        setPlaying(true);
        void audio.play().catch(() => setError("Could not play clip."));
      }}><Icon icon={faPlay} /> Play {clock(Math.max(1, Math.floor(item.duration_ms / 1000)))}</button>}
      {item.transcribed && <small>Transcribed</small>}
      {edit && !item.transcribed && (permissions().transcription ? <>
        <button type="button" disabled={busy} className="quiet-link" onClick={() => act("both")}>Transcribe · keep both</button>
        <button type="button" disabled={busy} className="quiet-link" onClick={() => act("text")}>Transcript only</button>
      </> : <small>{permissions().reason}</small>)}
    </> : <>
      <button type="button" className="media-thumb" onMouseEnter={e => placeCaption(e.currentTarget)}
        onFocus={e => placeCaption(e.currentTarget)} onClick={() => { setView(true); dialog.current?.showModal(); }}>
        <img loading="lazy" src={path + "?thumb=1"} alt={item.caption || "View image"} />
      </button>
      <dialog ref={dialog} onClose={() => setView(false)} aria-label="Image viewer">
        <button className="btn" type="button" onClick={() => dialog.current?.close()}>Close</button>
        {view && <img src={path} alt={item.caption || "Session image"} />}
        {view && item.caption && <p>{item.caption}</p>}
      </dialog>
    </>}
    {item.caption && <figcaption>{item.caption}</figcaption>}
    {edit && <button disabled={busy} type="button" className="quiet-link" onClick={() => act("remove")}>Remove</button>}
    {error && <small role="alert">{error}</small>}
  </figure>;
}

export function Attachments({ media, edit = false, refresh }: { media?: Media[]; edit?: boolean; refresh?: () => void }) {
  if (!media?.length) return null;
  const images = media.filter(item => !item.duration_ms);
  const clips = media.filter(item => item.duration_ms);
  const render = (item: Media) => <Saved key={item.id} item={item} edit={edit} refresh={refresh} />;
  return <div className="session-media">
    {!!images.length && <div className="media-images">{images.map(render)}</div>}
    {clips.map(render)}
  </div>;
}
