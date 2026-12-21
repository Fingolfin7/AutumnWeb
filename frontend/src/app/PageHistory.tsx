import { createContext, useContext, useState, type ComponentProps, type ReactNode } from "react";
import { createPath, ScrollRestoration, useLocation, useNavigate, useNavigationType } from "react-router";
import { faArrowLeft } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { AppLink } from "./links";

const PreviousPage = createContext<string | undefined>(undefined);

/* Remember only entries seen by this router. A direct visit has no known
   predecessor, even if the tab has a long history on other sites. */
export function PageHistory({ children }: { children: ReactNode }) {
  const location = useLocation();
  const action = useNavigationType();
  const entry = { key: location.key, href: createPath(location) };
  const [history, setHistory] = useState({ pages: [entry], index: 0 });
  const { pages, index } = history;
  if (pages[index]?.key !== entry.key) {
    if (action === "POP") {
      const target = pages.findIndex((page) => page.key === entry.key);
      setHistory(target < 0 ? { pages: [entry], index: 0 } : { pages, index: target });
    } else if (action === "REPLACE") {
      setHistory({ pages: pages.with(index, entry), index });
    } else {
      setHistory({ pages: [...pages.slice(0, index + 1), entry], index: index + 1 });
    }
  }
  return (
    <PreviousPage.Provider value={pages[index - 1]?.href}>
      <ScrollRestoration />
      {children}
    </PreviousPage.Provider>
  );
}

export function BackLink({ fallback, label = "Back", to }: { fallback: string; label?: string; to?: string | null }) {
  const previous = useContext(PreviousPage);
  return (
    <ReturnLink className="btn btn--ghost" href={to ?? previous ?? fallback}>
      <Icon icon={faArrowLeft} /> {label}
    </ReturnLink>
  );
}

/* Explicit destinations (like All settings) still work on a direct visit.
   Modifiers and opening in another tab keep normal link behavior. */
export function ReturnLink({ href, ...props }: ComponentProps<typeof AppLink>) {
  const previous = useContext(PreviousPage);
  const navigate = useNavigate();
  return (
    <AppLink
      {...props}
      href={href}
      replace
      onClick={(event) => {
        if (href !== previous || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
        event.preventDefault();
        void navigate(-1);
      }}
    />
  );
}

/* A completed form shouldn't be the next stop on browser Back. Reuse an
   existing destination when possible, keeping its filters and position. */
export function useFinishForm() {
  const previous = useContext(PreviousPage);
  const navigate = useNavigate();
  return (destination: string) => {
    if (previous?.split(/[?#]/)[0] === destination || previous === destination) void navigate(-1);
    else void navigate(destination, { replace: true });
  };
}
