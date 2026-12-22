import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation } from "react-router";
import { faArrowUp, faBook, faChartArea, faFolder, faSearch, faStop, faSun, type IconDefinition } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { bootstrap } from "@/bootstrap";
import { fetchPreferences } from "@/features/profile/api";
import { applyBackground } from "@/features/profile/shell";
import { Clock, Flood, NowPanel, useFeaturedTimer, useStatusBar } from "@/features/timers/NowPanel";
import { useHue } from "@/lib/hue";
import { AccountMenu } from "./AccountMenu";
import { openPalette } from "./CommandPalette";
import { useActiveContext } from "./context";
import { AppLink, urls } from "./links";
import { useIsNight, useWide } from "./theme";

interface Destination {
  href: string;
  label: string;
  /** Path prefixes that mark this one as where you are. */
  match: string[];
}

const PROJECT_PATHS = ["/projects", "/create_project", "/update_project", "/delete_project", "/merge_projects", "/create_subproject", "/update_subproject", "/delete_subproject", "/merge_subprojects"];
const TODAY: Destination = { href: urls.home(), label: "Today", match: ["/"] };
const JOURNAL: Destination = { href: urls.sessions(), label: "Journal", match: ["/sessions", "/update_session", "/delete_session"] };
const PROJECTS: Destination = { href: urls.projects(), label: "Projects", match: PROJECT_PATHS };
const TIMERS: Destination = { href: urls.timers(), label: "Timers", match: ["/timers", "/start_timer", "/stop_timer", "/remove_timer"] };
const lookBack = (): Destination[] => [
  { href: urls.charts(), label: "Charts", match: ["/charts"] },
  { href: urls.weeklyReview(), label: "Review", match: ["/review"] },
  ...(bootstrap().profile.insights_access_enabled ? [{ href: urls.insights(), label: "Insights", match: ["/insights"] }] : []),
];

const here = ({ match }: Destination, pathname: string) => match.some((prefix) => (prefix === "/" ? pathname === "/" : pathname.startsWith(prefix)));

/* On the desk: the "now" column, always there, and the page beside it. On a
   phone: the page over five tabs, with the running timer riding above them. */
export function Shell({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const wide = useWide();
  const night = useIsNight();
  const { featured } = useFeaturedTimer();
  const hueOf = useHue();
  const hue = featured ? hueOf(featured.project.id) : "is-idle";
  const flooded = pathname === "/" || pathname === urls.timers();
  useDailyBackdrop();
  useStatusBar(wide || flooded ? ".flood-layer:last-child" : "body", hue, wide, flooded, night, pathname);

  return (
    <div className={`app${flooded ? " app--flooded" : ""}`}>
      {wide ? (
        <aside className={`trunk ${hue}`} aria-label="Now">
          <Flood hue={hue} />
          <header className="trunk-head">
            <Brand />
            <ContextSwitch />
          </header>
          <NowPanel note={pathname !== urls.timers() && !pathname.startsWith("/stop_timer")} card={pathname !== urls.timers()} />
        </aside>
      ) : null}
      <div className="page">
        <header className="page-bar">
          {wide ? (
            <nav className="nav" aria-label="Primary">
              {[TODAY, JOURNAL, PROJECTS, TIMERS, ...lookBack()].map((item) => (
                <AppLink key={item.href} className="nav-link" href={item.href} aria-current={here(item, pathname) ? "page" : undefined}>
                  {item.label}
                </AppLink>
              ))}
            </nav>
          ) : (
            <ContextSwitch />
          )}
          <button className="search-button" type="button" onClick={openPalette}>
            <Icon icon={faSearch} />
            <span>Search or start</span>
            {wide ? <kbd>Ctrl K</kbd> : null}
          </button>
          <AccountMenu />
        </header>
        {!wide && lookBack().some((item) => here(item, pathname)) ? (
          <nav className="subnav" aria-label="Look back">
            {lookBack().map((item) => (
              <AppLink key={item.href} href={item.href} aria-current={here(item, pathname) ? "page" : undefined}>
                {item.label}
              </AppLink>
            ))}
          </nav>
        ) : null}
        <main className="screen" ref={main} tabIndex={-1}>
          {children}
        </main>
      </div>
      {wide ? null : <PhoneTabs pathname={pathname} hue={hue} mini={!flooded && !pathname.startsWith("/stop_timer")} />}
      <BackToTop onFocusTop={() => main.current?.focus({ preventScroll: true })} />
    </div>
  );
}

function Brand() {
  return (
    <AppLink className="brand" href={urls.home()}>
      <img src={bootstrap().static.leaf} alt="" />
      <span>Autumn</span>
    </AppLink>
  );
}

function PhoneTabs({ pathname, hue, mini }: { pathname: string; hue: string; mini: boolean }) {
  const { featured, others } = useFeaturedTimer();
  const back = lookBack();
  const tab = (item: Destination, icon: IconDefinition, active = here(item, pathname)) => (
    <AppLink key={item.href} className="tab" href={item.href} aria-current={active ? "page" : undefined}>
      <Icon icon={icon} />
      <span>{item.label}</span>
    </AppLink>
  );
  return (
    <div className="dock">
      {featured && mini ? (
        <div className={`mini ${hue}`}>
          <AppLink className="mini-timer" href={urls.timers()}>
            <span className="mini-name">{featured.project.name}</span>
            {others.length ? <span className="mini-more">and {others.length} more</span> : null}
            <span className="mini-clock">
              <Clock start={featured.start} />
            </span>
          </AppLink>
          <AppLink className="mini-stop" href={urls.stopTimer(featured.id)} aria-label={`Stop ${featured.project.name}`}>
            <Icon icon={faStop} />
          </AppLink>
        </div>
      ) : null}
      <nav className="tabs" aria-label="Primary">
        {tab(TODAY, faSun)}
        {tab(JOURNAL, faBook)}
        <AppLink className={`tab tab--now ${hue}`} href={urls.timers()} aria-current={here(TIMERS, pathname) ? "page" : undefined}>
          <span className="tab-ring" aria-hidden="true">
            <i />
          </span>
          <span>{TIMERS.label}</span>
        </AppLink>
        {tab(PROJECTS, faFolder)}
        {tab({ ...back[0]!, label: "Look back" }, faChartArea, back.some((item) => here(item, pathname)))}
      </nav>
    </div>
  );
}

/* A day-long tab still gets tomorrow's picture. */
function useDailyBackdrop() {
  useEffect(() => {
    const interval = 60 * 60 * 1000;
    let lastCheck = Date.now();
    let disposed = false;
    let checking = false;
    const refresh = () => {
      if (document.hidden || checking || Date.now() - lastCheck < interval) return;
      checking = true;
      lastCheck = Date.now();
      void fetchPreferences()
        .then((prefs) => {
          if (!disposed && prefs.automatic_background && prefs.background.image_url) applyBackground(prefs.background);
        })
        .catch(() => {
          // Retry on the next check if the connection is unavailable.
          lastCheck = 0;
        })
        .finally(() => {
          checking = false;
        });
    };
    const id = window.setInterval(refresh, interval);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      disposed = true;
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);
}

function BackToTop({ onFocusTop }: { onFocusTop: () => void }) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const update = () => setVisible(window.scrollY >= window.innerHeight);
    update();
    window.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => {
      window.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
    };
  }, []);

  if (!visible) return null;
  return (
    <button
      className="back-to-top"
      type="button"
      aria-label="Back to top"
      title="Back to top"
      onClick={() => {
        onFocusTop();
        const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        window.scrollTo({ top: 0, behavior: reduced ? "instant" : "smooth" });
      }}
    >
      <Icon icon={faArrowUp} />
    </button>
  );
}

function ContextSwitch() {
  const { contextId, contexts, setContextId } = useActiveContext();
  if (!contexts.length) return null;
  return (
    <div className="context-switch">
      <label className="sr-only" htmlFor="context-switch">
        Active context
      </label>
      <select
        id="context-switch"
        value={contextId === null ? "all" : String(contextId)}
        onChange={(event) => void setContextId(event.target.value === "all" ? null : Number(event.target.value))}
      >
        <option value="all">All contexts</option>
        {contexts.map((ctx) => (
          <option key={ctx.id} value={ctx.id}>
            {ctx.name}
          </option>
        ))}
      </select>
    </div>
  );
}
