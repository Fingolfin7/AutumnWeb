import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BOOTSTRAP_REFRESHED, bootstrap } from "@/bootstrap";
import { requestJson } from "@/api/client";
import { contextsQuery } from "@/api/meta";
import { useToast } from "./toasts";
import { errorMessage } from "@/api/errors";

/* The active context narrows the dashboard, projects, sessions, timers,
   charts and Insights. It is kept on the server (session + Profile) so
   server-rendered pages agree, and mirrored here so a switch re-scopes every
   query without a page reload. */
interface ActiveContextValue {
  contextId: number | null;
  contexts: { id: number; name: string }[];
  setContextId: (id: number | null) => Promise<void>;
  /** Query-string value for API filters: undefined means "all contexts". */
  contextIdsParam: string | undefined;
}

const ActiveContext = createContext<ActiveContextValue | null>(null);

export function useActiveContext(): ActiveContextValue {
  const value = useContext(ActiveContext);
  if (!value) throw new Error("useActiveContext outside ActiveContextProvider");
  return value;
}

export function ActiveContextProvider({ children }: { children: ReactNode }) {
  const [chosenId, setLocal] = useState<number | null>(bootstrap().active_context_id);
  const [seed, setSeed] = useState(() => ({ contexts: bootstrap().contexts, at: Date.now() }));
  /* Never fetches; follows the list the pages load, so a context created,
     renamed or deleted since the page opened shows here too. */
  const listed = useQuery({ ...contextsQuery(), enabled: false });
  const contexts = listed.data && listed.dataUpdatedAt > seed.at ? listed.data : seed.contexts;
  const contextId = contexts.some((context) => context.id === chosenId) ? chosenId : null;
  const queryClient = useQueryClient();
  const toast = useToast();

  /* Something replaced the account's data in place (a backup restore) and
     refreshed the bootstrap blob: follow it without a reload. */
  useEffect(() => {
    const follow = () => {
      setSeed({ contexts: bootstrap().contexts, at: Date.now() });
      setLocal(bootstrap().active_context_id);
    };
    window.addEventListener(BOOTSTRAP_REFRESHED, follow);
    return () => window.removeEventListener(BOOTSTRAP_REFRESHED, follow);
  }, []);

  const setContextId = useCallback(
    async (id: number | null) => {
      const previous = contextId;
      setLocal(id);
      try {
        await requestJson("PATCH", "/api/v2/me/preferences/", { active_context_id: id });
      } catch (error) {
        setLocal(previous);
        toast.error(`Couldn't switch context: ${errorMessage(error)}`);
        return;
      }
      await queryClient.invalidateQueries();
    },
    [contextId, queryClient, toast],
  );

  const value = useMemo<ActiveContextValue>(
    () => ({
      contextId,
      contexts,
      setContextId,
      contextIdsParam: contextId === null ? undefined : String(contextId),
    }),
    [contextId, contexts, setContextId],
  );

  return <ActiveContext.Provider value={value}>{children}</ActiveContext.Provider>;
}
