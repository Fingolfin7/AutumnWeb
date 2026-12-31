import { useEffect, useId, useRef, useState, type ClipboardEventHandler, type KeyboardEvent } from "react";
import { faLink, faMicrophone } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "./Icon";

/* The session note editor: a markdown toolbar (bold, italic, link), speech
   dictation where the browser has it, and a textarea. A null `label` leaves
   the caption to the caller. Dictation inserts at the caret, replacing the
   selection, and keeps listening across the browser's automatic stops until
   you press Stop. */

export function NoteEditor({
  value,
  onChange,
  onPaste,
  id,
  label = "Note",
  placeholder = "Note",
  rows,
  autoFocus,
  error,
}: {
  value: string;
  onChange: (value: string) => void;
  onPaste?: ClipboardEventHandler<HTMLTextAreaElement>;
  id?: string;
  label?: string | null;
  placeholder?: string;
  rows?: number;
  autoFocus?: boolean;
  error?: string | string[] | null;
}) {
  const generated = useId();
  const textareaId = id ?? `note-${generated}`;
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const supported = recognitionConstructor() !== undefined;
  const [status, setStatus] = useState(supported ? "" : "Dictation unavailable in this browser.");
  const [dictating, setDictating] = useState(false);

  /* Latest callback for the dictation session, which outlives renders. */
  const onChangeRef = useRef(onChange);
  useEffect(() => {
    onChangeRef.current = onChange;
  });

  const dictation = useRef<Dictation | null>(null);
  useEffect(() => {
    if (!supported) return;
    const controller = createDictation({
      textarea: () => textareaRef.current,
      emit: (next) => onChangeRef.current(next),
      setStatus,
      setDictating,
    });
    dictation.current = controller;
    return () => {
      controller.dispose();
      dictation.current = null;
    };
  }, [supported]);

  const apply = (edit: (textarea: HTMLTextAreaElement) => void) => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    edit(textarea);
    onChange(textarea.value);
    textarea.focus();
  };

  const wrap = (before: string, after: string) =>
    apply((textarea) => {
      const { selectionStart: start, selectionEnd: end } = textarea;
      const selected = textarea.value.slice(start, end);
      textarea.setRangeText(`${before}${selected}${after}`, start, end, "end");
      if (!selected) textarea.setSelectionRange(start + before.length, start + before.length);
    });

  const insertLink = () => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    const { selectionStart: start, selectionEnd: end } = textarea;
    const selected = textarea.value.slice(start, end) || "link text";
    const url = window.prompt("Enter URL", "https://");
    if (!url) return;
    textarea.setRangeText(`[${selected}](${url})`, start, end, "end");
    onChange(textarea.value);
    textarea.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
    if (event.key === "b") {
      event.preventDefault();
      wrap("**", "**");
    } else if (event.key === "i") {
      event.preventDefault();
      wrap("*", "*");
    }
  };

  const errors = error ? (Array.isArray(error) ? error : [error]) : [];

  return (
    <div className="field note-editor-field">
      {label ? <label htmlFor={textareaId}>{label}</label> : null}
      <div className="note-editor-shell">
        <div className="note-editor-toolbar" role="toolbar" aria-label="Note formatting">
          <button type="button" className="note-tool-button" title="Bold (Ctrl+B)" aria-label="Bold" onClick={() => wrap("**", "**")}>
            <b>B</b>
          </button>
          <button type="button" className="note-tool-button" title="Italic (Ctrl+I)" aria-label="Italic" onClick={() => wrap("*", "*")}>
            <i>I</i>
          </button>
          <button type="button" className="note-tool-button" title="Link" aria-label="Link" onClick={insertLink}>
            <Icon icon={faLink} />
          </button>
          <span className="note-toolbar-divider" aria-hidden="true" />
          <button
            type="button"
            className={`note-tool-button dictate-button${dictating ? " listening" : ""}`}
            disabled={!supported}
            aria-pressed={supported ? dictating : undefined}
            onClick={() => dictation.current?.toggle()}
          >
            <Icon icon={faMicrophone} />
            <span>{!supported ? "Unavailable" : dictating ? "Stop" : "Dictate"}</span>
          </button>
        </div>
        <textarea
          ref={textareaRef}
          id={textareaId}
          value={value}
          rows={rows}
          placeholder={placeholder}
          autoFocus={autoFocus}
          onChange={(event) => onChange(event.target.value)}
          onPaste={onPaste}
          onKeyDown={onKeyDown}
        />
      </div>
      <small data-note-status="" aria-live="polite">
        {status}
      </small>
      {errors.length ? (
        <ul className="errorlist">
          {errors.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/* The Web Speech API is only in Chromium and Safari (webkit-prefixed). The
   typings aren't in lib.dom, so the slice used here is declared. */

interface RecognitionResult {
  isFinal: boolean;
  0?: { transcript: string };
}
interface RecognitionEvent {
  resultIndex: number;
  results: ArrayLike<RecognitionResult>;
}
interface Recognition {
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  lang: string;
  start(): void;
  stop(): void;
  abort(): void;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onresult: ((event: RecognitionEvent) => void) | null;
  onaudiostart: (() => void) | null;
  onsoundstart: (() => void) | null;
  onspeechstart: (() => void) | null;
  onspeechend: (() => void) | null;
}
type RecognitionConstructor = new () => Recognition;

function recognitionConstructor(): RecognitionConstructor | undefined {
  const w = window as { SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

const joinTranscriptParts = (left: string, right: string) => [left, right].filter(Boolean).join(" ");

interface Dictation {
  toggle(): void;
  dispose(): void;
}

function createDictation(deps: {
  textarea: () => HTMLTextAreaElement | null;
  emit: (value: string) => void;
  setStatus: (message: string) => void;
  setDictating: (value: boolean) => void;
}): Dictation {
  const Ctor = recognitionConstructor()!;
  const recognition = new Ctor();
  recognition.continuous = true;
  recognition.interimResults = true;
  recognition.maxAlternatives = 1;

  let listening = false;
  let shouldListen = false;
  let restartTimer: number | null = null;
  let anchorStart: number | null = null;
  let anchorEnd: number | null = null;
  let committed = "";
  let finalStatus = "";

  const clearRestart = () => {
    if (restartTimer !== null) {
      window.clearTimeout(restartTimer);
      restartTimer = null;
    }
  };

  const setIdle = () => {
    listening = false;
    deps.setDictating(false);
    deps.setStatus(finalStatus || "Dictation stopped.");
  };

  const resetTranscript = () => {
    anchorStart = null;
    anchorEnd = null;
    committed = "";
    finalStatus = "";
  };

  const stop = () => {
    shouldListen = false;
    clearRestart();
    if (listening) recognition.stop();
    else setIdle();
  };

  /* Insert the transcript so far at the caret captured when it began; each
     update replaces the previous insertion. */
  const render = (interim: string) => {
    const textarea = deps.textarea();
    if (!textarea) return;
    if (anchorStart === null || anchorEnd === null) {
      anchorStart = textarea.selectionStart || textarea.value.length;
      anchorEnd = textarea.selectionEnd || anchorStart;
    }
    const transcript = joinTranscriptParts(committed, interim);
    if (!transcript) return;
    const start = anchorStart;
    const end = anchorEnd;
    const needsLeadingSpace = start > 0 && !/\s$/.test(textarea.value.slice(0, start));
    const insertion = `${needsLeadingSpace ? " " : ""}${transcript}`;
    textarea.setRangeText(insertion, start, end, "end");
    anchorEnd = start + insertion.length;
    deps.emit(textarea.value);
    textarea.focus();
  };

  recognition.onstart = () => {
    listening = true;
    finalStatus = "";
    deps.setDictating(true);
    deps.setStatus("Listening...");
  };

  recognition.onend = () => {
    clearRestart();
    if (!shouldListen) {
      setIdle();
      resetTranscript();
      return;
    }
    /* Browsers end a continuous session after a pause; pick it back up. */
    listening = false;
    deps.setStatus("Still listening...");
    restartTimer = window.setTimeout(() => {
      if (shouldListen && !listening) recognition.start();
    }, 150);
  };

  recognition.onaudiostart = () => deps.setStatus("Microphone connected. Listening...");
  recognition.onsoundstart = () => deps.setStatus("Sound detected...");
  recognition.onspeechstart = () => deps.setStatus("Speech detected...");
  recognition.onspeechend = () => deps.setStatus("Speech ended. Processing...");

  recognition.onerror = (event) => {
    const code = event.error;
    if (code === "no-speech") {
      deps.setStatus("No speech detected. Keep talking or try again.");
      return;
    }
    if (code === "aborted") {
      shouldListen = false;
      finalStatus = "Dictation stopped.";
      setIdle();
      resetTranscript();
      return;
    }
    finalStatus =
      code === "not-allowed" || code === "service-not-allowed"
        ? "Microphone access was blocked. Please allow microphone permissions and try again."
        : `Dictation error (${code}). Please try again.`;
    stop();
  };

  recognition.onresult = (event) => {
    let finalTranscript = "";
    let interim = "";
    for (let index = event.resultIndex; index < event.results.length; index += 1) {
      const result = event.results[index];
      const chunk = result?.[0]?.transcript.trim();
      if (!result || !chunk) continue;
      if (result.isFinal) finalTranscript = joinTranscriptParts(finalTranscript, chunk);
      else interim = joinTranscriptParts(interim, chunk);
    }
    if (finalTranscript) committed = joinTranscriptParts(committed, finalTranscript);
    if (!committed && !interim) return;
    render(interim);
    deps.setStatus(shouldListen ? "Listening..." : "Added dictated text.");
  };

  return {
    toggle() {
      if (shouldListen) {
        stop();
        return;
      }
      resetTranscript();
      shouldListen = true;
      recognition.lang = navigator.language;
      try {
        recognition.start();
      } catch {
        /* start() throws if a session is already running; onend restarts it. */
      }
    },
    dispose() {
      shouldListen = false;
      clearRestart();
      recognition.onstart = recognition.onend = recognition.onerror = recognition.onresult = null;
      recognition.onaudiostart = recognition.onsoundstart = recognition.onspeechstart = recognition.onspeechend = null;
      try {
        recognition.abort();
      } catch {
        /* nothing to abort */
      }
    },
  };
}
