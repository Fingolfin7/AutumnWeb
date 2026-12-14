import { bootstrap } from "@/bootstrap";

/* A stop can reach the server and still not save what it carried: the timer
   was already stopped elsewhere (409 already_stopped), it was deleted there,
   or the server refused the stop. The note and reading typed for it are kept
   here, on this device, until the user adds them to the session, copies them
   or lets them go (app/UnsentStops.tsx). Nothing typed is dropped silently. */

export interface UnsentStop {
  key: string;
  /** The session the stop was for; null when it no longer exists. */
  sessionId: number | null;
  project: string;
  note?: string;
  reading?: number;
  /** Why it wasn't saved, in the server's words. */
  reason: string;
  at: string;
}

const storageKey = () => `autumn:unsent-stops:${bootstrap().user.id}`;
const listeners = new Set<() => void>();
let cache: UnsentStop[] | null = null;

function load(): UnsentStop[] {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(storageKey()) ?? "[]") as UnsentStop[];
    return Array.isArray(parsed) ? parsed.filter((item) => item && typeof item.key === "string") : [];
  } catch {
    return cache ?? [];
  }
}

function save(items: UnsentStop[]) {
  cache = items;
  try {
    if (items.length) window.localStorage.setItem(storageKey(), JSON.stringify(items));
    else window.localStorage.removeItem(storageKey());
  } catch {
    /* storage unavailable: kept in this tab only */
  }
  for (const listener of listeners) listener();
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => {
    if (event.key === null || event.key === storageKey()) {
      cache = load();
      for (const listener of listeners) listener();
    }
  });
}

export function unsentStops(): UnsentStop[] {
  if (!cache) cache = load();
  return cache;
}

export function subscribeUnsentStops(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Keep a stop's note and reading. Nothing to keep (no note, no reading): no-op. */
export function keepUnsentStop(item: Omit<UnsentStop, "key" | "at">): UnsentStop | null {
  const note = item.note?.trim() ? item.note : undefined;
  const reading = typeof item.reading === "number" && Number.isFinite(item.reading) ? item.reading : undefined;
  if (note === undefined && reading === undefined) return null;
  const kept: UnsentStop = {
    ...item,
    note,
    reading,
    key: crypto.randomUUID(),
    at: new Date().toISOString(),
  };
  save([...load(), kept]);
  return kept;
}

export function forgetUnsentStop(key: string) {
  save(load().filter((item) => item.key !== key));
}

/** What the server said a 409 already_stopped didn't save, if that's the answer. */
export function alreadyStoppedUnsaved(code: string | undefined, details: unknown): { note?: string; reading?: number } | null {
  if (code !== "already_stopped" || !details || typeof details !== "object") return null;
  const unsaved = (details as { unsaved?: { note?: string; reading?: number } }).unsaved;
  return unsaved ?? {};
}

/** Whether `part` already stands in `text` as whole lines. A shorter note
    that only appears inside a longer line ("ok" in "it's ok") does not count,
    so it is still offered for recovery. Mirrors the server's check. */
export function hasWholeLines(text: string, part: string): boolean {
  const t = text.trim();
  const p = part.trim();
  if (!p) return true;
  for (let i = t.indexOf(p); i !== -1; i = t.indexOf(p, i + 1)) {
    const end = i + p.length;
    if ((i === 0 || t[i - 1] === "\n") && (end === t.length || t[end] === "\n")) return true;
  }
  return false;
}

/** The session note with a kept stop note added. A note that extends the
    session's note replaces it, anything else joins it as a new paragraph,
    and a note already there leaves it unchanged. */
export function joinUnsentNote(server: string, note: string): string {
  const current = server.trim();
  const added = note.trim();
  if (hasWholeLines(current, added)) return server;
  if (!current || added.startsWith(current)) return added;
  return `${server.trimEnd()}\n\n${added}`;
}

/** Test hook. */
export function resetUnsentStopsForTests() {
  cache = null;
  listeners.clear();
}
