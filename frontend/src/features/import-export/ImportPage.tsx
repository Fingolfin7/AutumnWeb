import { useEffect, useRef, useState, type FormEvent } from "react";
import { faFileImport } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { useToast } from "@/app/toasts";
import { requestJson } from "@/api/client";
import { errorMessage } from "@/api/errors";
import { useContexts } from "@/api/meta";
import { useInvalidate } from "@/api/sync";
import { parseFormErrors } from "@/features/contexts-tags/formErrors";
import { parsePayload, readSse } from "@/features/insights/sse";
import { classifyMessage, isFinal, projectPercent, succeeded, type LogKind } from "./importStream";
import "./import.css";

interface LogLine {
  text: string;
  kind: LogKind;
}

/* Import: upload the file with its options, then follow the import live. */
export default function ImportPage() {
  const toast = useToast();
  const invalidate = useInvalidate();
  const contexts = useContexts();

  const [file, setFile] = useState<File | null>(null);
  const [contextId, setContextId] = useState("");
  const [newContext, setNewContext] = useState("");
  const [autumnImport, setAutumnImport] = useState(false);
  const [force, setForce] = useState(false);
  const [merge, setMerge] = useState(true);
  const [verbose, setVerbose] = useState(false);
  const [tolerance, setTolerance] = useState("0.5");
  const [errors, setErrors] = useState<Record<string, string[]>>({});

  const [started, setStarted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [lines, setLines] = useState<LogLine[]>([]);
  const [percent, setPercent] = useState<number | null>(null);

  const source = useRef<AbortController | null>(null);
  const log = useRef<HTMLDivElement>(null);

  useEffect(() => () => source.current?.abort(), []);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [lines]);

  const append = (text: string, kind = classifyMessage(text)) => setLines((current) => [...current, { text, kind }]);

  const finish = (ok: boolean) => {
    source.current?.abort();
    source.current = null;
    setBusy(false);
    if (ok) {
      setPercent(100);
      invalidate("projects", "sessions", "meta");
    }
  };

  const follow = async (uploadId: string) => {
    const controller = new AbortController();
    source.current = controller;
    const handle = (message: string) => {
      append(message);
      const reached = projectPercent(message);
      if (reached !== null) setPercent(reached);
      if (isFinal(message)) finish(succeeded(message) || message.includes("completed with skipped"));
    };
    try {
      const response = await fetch(`/api/v2/import/uploads/${uploadId}/stream/`, {
        credentials: "same-origin",
        headers: { Accept: "*/*", "X-Requested-With": "XMLHttpRequest" },
        signal: controller.signal,
      });
      if (!response.ok || !response.body) throw new Error(`Import could not start (HTTP ${response.status}).`);
      await readSse(response.body, ({ data }) => {
        if (!controller.signal.aborted) handle(String(parsePayload(data).message));
      });
      throw new Error("Connection lost. Please try again.");
    } catch (error) {
      /* finish() aborts the stream, so this one ended as it should. */
      if (controller.signal.aborted) return;
      append(`Error: ${error instanceof Error ? error.message : "Connection lost. Please try again."}`, "error");
      finish(false);
    }
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const found: Record<string, string[]> = {};
    if (!file) found.file = ["Choose a JSON file to import."];
    const tol = Number(tolerance);
    if (tolerance.trim() === "" || !Number.isFinite(tol) || tol < 0) {
      found.tolerance = ["Enter a number of minutes, 0 or more."];
    }
    setErrors(found);
    if (Object.keys(found).length || !file) return;

    const body = new FormData();
    body.append("file", file);
    body.append("autumn_import", String(autumnImport));
    body.append("force", String(force));
    body.append("merge", String(merge));
    body.append("verbose", String(verbose));
    body.append("tolerance", String(tol));
    if (contextId) body.append("import_context", contextId);
    if (newContext.trim()) body.append("import_context_new", newContext.trim());

    source.current?.abort();
    setBusy(true);
    setStarted(true);
    setLines([]);
    setPercent(null);
    setTitle(file.name);
    try {
      const { upload_id } = await requestJson<{ upload_id: string }>("POST", "/api/v2/import/uploads/", body);
      void follow(upload_id);
    } catch (error) {
      setErrors(parseFormErrors(error).fields);
      append(`Error: ${errorMessage(error)}`, "error");
      toast.error(errorMessage(error));
      setBusy(false);
    }
  };

  const fieldErrors = (name: string) =>
    errors[name]?.map((line) => (
      <p key={line} className="io-field-error" role="alert">
        {line}
      </p>
    ));

  const failed = !busy && lines.some((line) => line.kind === "error");

  return (
    <div className="import-page">
      <div className="desk-head">
        <div>
          <h1 className="page-title">Import</h1>
        </div>
      </div>

      <form className="fields" onSubmit={onSubmit} noValidate>
        <div className="split">
          <section className="slab slab-pad">
            <div className="field">
              <label htmlFor="import-file">JSON file</label>
              <input
                id="import-file"
                type="file"
                accept=".json,application/json"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
              {fieldErrors("file")}
            </div>

            <div className="field">
              <label htmlFor="import-context">Import under context</label>
              <select id="import-context" value={contextId} onChange={(event) => setContextId(event.target.value)}>
                <option value="">(Use file context / default)</option>
                {(contexts.data ?? []).map((context) => (
                  <option key={context.id} value={context.id}>
                    {context.name}
                  </option>
                ))}
              </select>
              {fieldErrors("import_context")}
            </div>

            <div className="field">
              <label htmlFor="import-context-new">Or create context</label>
              <input
                id="import-context-new"
                type="text"
                placeholder="New context name"
                value={newContext}
                onChange={(event) => setNewContext(event.target.value)}
              />
              <small className="muted">
                Optional. If provided, a new context will be created (or reused) and used for all imported projects.
              </small>
              {fieldErrors("import_context_new")}
            </div>

            <div className="check-row u-mt-4">
              <input
                id="import-autumn"
                type="checkbox"
                checked={autumnImport}
                onChange={(event) => setAutumnImport(event.target.checked)}
              />
              <label htmlFor="import-autumn">Autumn import</label>
            </div>
            {fieldErrors("autumn_import")}

            <div className="check-row">
              <input
                id="import-force"
                type="checkbox"
                checked={force}
                onChange={(event) => setForce(event.target.checked)}
              />
              <label htmlFor="import-force">Force</label>
            </div>
            {fieldErrors("force")}

            <div className="check-row">
              <input
                id="import-merge"
                type="checkbox"
                checked={merge}
                onChange={(event) => setMerge(event.target.checked)}
              />
              <label htmlFor="import-merge">Merge</label>
            </div>
            {fieldErrors("merge")}

            <div className="check-row">
              <input
                id="import-verbose"
                type="checkbox"
                checked={verbose}
                onChange={(event) => setVerbose(event.target.checked)}
              />
              <label htmlFor="import-verbose">Verbose</label>
            </div>
            {fieldErrors("verbose")}

            <div className="field u-mt-4">
              <label htmlFor="import-tolerance">Tolerance (minutes)</label>
              <input
                id="import-tolerance"
                type="number"
                step="any"
                min={0}
                value={tolerance}
                onChange={(event) => setTolerance(event.target.value)}
              />
              {fieldErrors("tolerance")}
            </div>

            <div className="form-actions">
              <button type="submit" className="btn btn--primary btn--lg" disabled={busy}>
                <Icon icon={faFileImport} /> {busy ? "Importing..." : "Import"}
              </button>
            </div>
          </section>

          {started ? (
            <section className="slab slab-pad stream-output" aria-live="polite">
              <h2 className="disclose-title">
                Importing{" "}
                <span className="text-orange">{title}</span>
              </h2>

              <div
                className={`meter stream-progress${busy && percent === null ? " is-indeterminate" : ""}`}
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={percent === null ? undefined : Math.round(percent)}
                aria-label="Import progress"
              >
                <div
                  className={`progress meter-fill ${failed ? "behind" : "complete"}`}
                  style={percent === null ? undefined : { width: `${percent}%` }}
                >
                  {percent === null ? "" : `${percent.toFixed(2)}%`}
                </div>
              </div>
              <div className="stream-log" ref={log}>
                {lines.map((line, index) => (
                  <div key={index} className={`log-entry${line.kind === "info" ? "" : ` ${line.kind}`}`}>
                    {line.text}
                  </div>
                ))}
              </div>
            </section>
          ) : null}
        </div>
      </form>
    </div>
  );
}
