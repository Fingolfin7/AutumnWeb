import { useEffect, useRef, useState } from "react";
import type { QueryClient } from "@tanstack/react-query";
import { createSyncStoragePersister } from "@tanstack/query-sync-storage-persister";
import {
  persistQueryClientRestore,
  persistQueryClientSave,
  removeOldestQuery,
  type PersistQueryClientOptions,
} from "@tanstack/react-query-persist-client";
import { bootstrap } from "@/bootstrap";

/* The last data for the screens you open most, kept on this device: a cold
   start on a phone paints from it at once (then refreshes), and with no
   signal the app still shows your timers, projects and recent sessions
   instead of an error. Per user, dropped on every new build and on logout. */

const PREFIX = "autumn:query-cache:";
const KEPT = new Set(["timers", "dashboard", "projects", "sessions", "tags", "contexts", "commitments"]);
/* Under setTimeout's 24.8-day ceiling: this is also the queries' gcTime. */
export const MAX_AGE = 21 * 24 * 60 * 60_000;
let loggedOut = false;

export function persistOptions(): Omit<PersistQueryClientOptions, "queryClient"> | null {
  let storage: Storage;
  try {
    storage = window.localStorage;
  } catch {
    return null;
  }
  const userId = bootstrap().user.id;
  if (!userId) return null;
  return {
    persister: createSyncStoragePersister({
      storage: {
        getItem: (key) => storage.getItem(key),
        removeItem: (key) => storage.removeItem(key),
        setItem: (key, value) => {
          if (!loggedOut) storage.setItem(key, value);
        },
      },
      key: `${PREFIX}${userId}`,
      throttleTime: 0,
      /* Over quota: shed the oldest queries until it fits. */
      retry: removeOldestQuery,
    }),
    maxAge: MAX_AGE,
    buster: __BUILD_ID__,
    dehydrateOptions: {
      shouldDehydrateQuery: (query) =>
        query.state.status === "success" && KEPT.has(String(query.queryKey[0])),
    },
  };
}

/* Throttle before dehydrate(), not just before localStorage.setItem().
   Seeding N subproject lists otherwise walks the growing cache 2N times. */
export function subscribeToSaves(options: PersistQueryClientOptions) {
  let pending: number | undefined;
  const schedule = () => {
    if (pending !== undefined || loggedOut) return;
    pending = window.setTimeout(() => {
      pending = undefined;
      if (!loggedOut) void persistQueryClientSave(options);
    }, 2_000);
  };
  const queries = options.queryClient.getQueryCache().subscribe(({ type, query }) => {
    if ((type === "updated" || type === "removed" || type === "added") && KEPT.has(String(query.queryKey[0]))) {
      schedule();
    }
  });
  const mutations = options.queryClient.getMutationCache().subscribe(({ type }) => {
    if (type === "updated" || type === "removed" || type === "added") schedule();
  });
  return () => {
    queries();
    mutations();
    window.clearTimeout(pending);
  };
}

export function useSavedQueries(client: QueryClient, enabled: boolean) {
  const [options] = useState(() => (enabled ? persistOptions() : null));
  const [restoring, setRestoring] = useState(!!options);
  const started = useRef(false);
  useEffect(() => {
    if (!options) return;
    const config = { ...options, queryClient: client };
    if (!restoring) return subscribeToSaves(config);
    if (started.current) return;
    started.current = true;
    // A broken or expired device copy must never block the live app.
    void persistQueryClientRestore(config).then(() => setRestoring(false), () => setRestoring(false));
  }, [client, options, restoring]);
  return restoring;
}

/** Forget every user's saved data on this device (logout), including the
    service worker's offline copy of the app page. */
export function clearPersistedQueries() {
  loggedOut = true;
  navigator.serviceWorker?.controller?.postMessage({ type: "forget-shell" });
  try {
    const storage = window.localStorage;
    for (const key of Object.keys(storage)) if (key.startsWith(PREFIX)) storage.removeItem(key);
  } catch {
    /* storage unavailable */
  }
}
