import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { faSearch, faSlidersH } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { OptionPicker } from "@/components/OptionPicker";
import { Empty, ErrorState, Skeleton } from "@/components/states";
import { SegmentedControl } from "@/components/ui";
import { JournalDensityControl } from "@/components/SessionNote";
import { MarkdownActions } from "@/components/MarkdownActions";
import { AppLink, urls } from "@/app/links";
import { useActiveContext } from "@/app/context";
import { useAllProjects, useContexts, useQueuedOps, useTags } from "@/api/meta";
import { formatJournalDate, formatJournalDuration, localDateKey } from "@/lib/format";
import { groupByDay } from "@/lib/sessions";
import { sessionListMarkdown } from "@/lib/journalMarkdown";
import { JournalDay, SessionBand } from "./SessionBand";
import { fetchAllSessionPages, mergeSessionPages, readSessionOrder, saveSessionOrder, useBestMatchOrder, pendingSessions, useSessionList, useSessionTotals, type SessionFilters } from "./api";
import { semanticSearchAvailable } from "@/features/charts/api";
import { RelatedSlider } from "@/features/search/RelatedSlider";
import { SavedViews } from "@/features/search/SavedViewsBar";
import { useRelatedSummary } from "@/features/search/api";
import { fixed2, parseSimilarity, similarityScale } from "@/features/search/similarity";
import { bootstrap } from "@/bootstrap";

/* URL <-> filter state. The URL is the source of truth so a filtered view can
   be bookmarked, shared between devices and survives a reload. */
interface FilterState {
  search: string;
  order: "newest" | "best";
  start_date: string;
  end_date: string;
  context: string;
  note_snippet: string;
  tags: number[];
  projects: number[];
  projectMode: "include" | "exclude";
  /** The Related slider's cutoff; null = the account's default. */
  similarity: number | null;
}

function readFilters(params: URLSearchParams): FilterState {
  const ids = (name: string) =>
    params
      .getAll(name)
      .flatMap((value) => value.split(","))
      .map(Number)
      .filter((n) => Number.isInteger(n) && n > 0);
  const include = ids("include_projects");
  const exclude = ids("exclude_projects");
  return {
    search: params.get("search") ?? "",
    order: readSessionOrder(params),
    start_date: params.get("start_date") ?? "",
    end_date: params.get("end_date") ?? "",
    context: params.get("context") ?? "",
    note_snippet: params.get("note_snippet") ?? "",
    tags: ids("tags"),
    projects: include.length ? include : exclude,
    projectMode: include.length ? "include" : "exclude",
    similarity: parseSimilarity(params.get("similarity"), similarityScale()),
  };
}

function writeFilters(state: FilterState): URLSearchParams {
  const params = new URLSearchParams();
  for (const key of ["search", "start_date", "end_date", "context", "note_snippet"] as const) {
    if (state[key]) params.set(key, state[key]);
  }
  if (state.search) params.set("order", state.order);
  if (state.tags.length) params.set("tags", state.tags.join(","));
  if (state.projects.length) params.set(state.projectMode === "include" ? "include_projects" : "exclude_projects", state.projects.join(","));
  if (state.search && state.similarity !== null) params.set("similarity", fixed2(state.similarity));
  return params;
}

export default function SessionsPage() {
  const [params, setParams] = useSearchParams();
  const applied = useMemo(() => readFilters(params), [params]);
  const [draft, setDraft] = useState<FilterState>(applied);
  const [searchText, setSearchText] = useState(applied.search);
  const [sheetOpen, setSheetOpen] = useState(false);
  /* Back/forward changes the URL under us: follow it. */
  useEffect(() => setSearchText(applied.search), [applied.search]);
  const { contextIdsParam } = useActiveContext();
  const projects = useAllProjects();
  const tags = useTags();
  const contexts = useContexts();

  const best = !!applied.search && semanticSearchAvailable() && applied.order === "best";
  const apiFilters: SessionFilters = {
    ordering: best ? "best" : "relevance",
    search: applied.search,
    start_date: applied.start_date,
    end_date: applied.end_date,
    note_snippet: applied.note_snippet,
    context_ids: applied.context && applied.context !== "all" ? applied.context : applied.context === "all" ? undefined : contextIdsParam,
    tag_ids: applied.tags.join(","),
    ...(applied.projectMode === "include"
      ? { project_ids: applied.projects.join(",") }
      : { exclude_project_ids: applied.projects.join(",") }),
    ...(applied.search && applied.similarity !== null ? { similarity: applied.similarity } : {}),
  };
  const list = useSessionList(apiFilters);
  const relatedQuery = Object.fromEntries(Object.entries(apiFilters).filter(([, value]) => value));
  const summary = useRelatedSummary("sessions", relatedQuery, !!applied.search && semanticSearchAvailable());
  const relatedSummary = summary.data?.available ? summary.data : null;

  const depth = bootstrap().profile.search_ranker ?? "off";
  const aiOrder = useBestMatchOrder(apiFilters, depth, best && depth !== "off" && list.isSuccess);
  const ordered = best && aiOrder.data?.reranked ? aiOrder.data : null;
  const all = mergeSessionPages(list.data?.pages ?? [], ordered?.sessions);
  /* Sessions logged on this device that haven't synced yet join the plain
     list (no search or filter but the header's context). */
  const ops = useQueuedOps();
  const filtered = !!(applied.search || applied.start_date || applied.end_date || applied.note_snippet || applied.context || applied.tags.length || applied.projects.length);
  const waiting = filtered
    ? []
    : pendingSessions(ops).filter((session) => {
        const context = projects.data?.find((project) => project.id === session.project.id)?.context?.id;
        return !contextIdsParam || context === undefined || String(context) === contextIdsParam;
      });
  const direct = [...waiting, ...all.filter((s) => s.match !== "related")].sort((a, b) => (waiting.length ? Date.parse(b.end ?? "") - Date.parse(a.end ?? "") : 0));
  const related = all.filter((s) => s.match === "related");
  const total = (list.data?.pages[0]?.total ?? 0) + waiting.length + (ordered?.added ?? 0);
  const groups = groupByDay(direct);
  const totals = useSessionTotals(apiFilters, filtered);
  const loadMarkdown = async (signal: AbortSignal) => {
    const pages = await fetchAllSessionPages(apiFilters, { signal, loadedPages: list.data?.pages });
    // Reuse the visible ranking only if the base first page still matches.
    const originalIds = list.data?.pages[0]?.sessions.map(row => row.id).join(",");
    const freshIds = pages[0]?.sessions.map(row => row.id).join(",");
    if (ordered && originalIds !== freshIds) throw new Error("The ranked results changed. Refresh Sessions and try again.");
    const sessions = mergeSessionPages(pages, ordered?.sessions);
    const rows = waiting.length
      ? [...waiting, ...sessions].sort((a, b) => Date.parse(b.end ?? "") - Date.parse(a.end ?? ""))
      : sessions;
    return sessionListMarkdown(rows, { best, search: applied.search });
  };
  const preset = PRESETS.find((label) => {
    const range = sessionRange(label);
    return applied.start_date === range.start_date && applied.end_date === range.end_date;
  }) ?? (applied.start_date || applied.end_date ? "Custom" : "All");

  const pills = describeFilters(applied, {
    projects: projects.data ?? [],
    tags: tags.data ?? [],
    contexts: contexts.data ?? [],
  });

  const apply = (state: FilterState) => {
    setParams(writeFilters(state));
    setSheetOpen(false);
  };

  const onSearch = (event: FormEvent) => {
    event.preventDefault();
    apply({ ...applied, search: searchText.trim() });
  };

  const clearPill = (label: string) => {
    const reset = readFilters(new URLSearchParams());
    const fields: Record<string, (keyof FilterState)[]> = { From: ["start_date"], To: ["end_date"], Context: ["context"], Note: ["note_snippet"], Tags: ["tags"], Only: ["projects"], Excluding: ["projects"] };
    const next = { ...applied };
    for (const key of fields[label] ?? []) Object.assign(next, { [key]: reset[key] });
    setParams(writeFilters(next));
  };

  return (
    <div className="sessions-page">
      <div className="journal-title">
        <h1 className="page-title">Journal</h1>
        {total && !list.isError ? (
          <MarkdownActions
            key={JSON.stringify(apiFilters)}
            copyLabel={`Copy ${total.toLocaleString()} session${total === 1 ? "" : "s"} as Markdown`}
            filename="autumn-sessions.md"
            load={loadMarkdown}
            disabled={aiOrder.isPending && best && depth !== "off"}
            showDownload
          />
        ) : null}
        {all.length || waiting.length ? <JournalDensityControl /> : null}
      </div>
      <form className="fields journal-search" onSubmit={onSearch} role="search">
        <div className="journal-controls">
          <div className="searchbar">
            <Icon icon={faSearch} className="muted" />
            <label className="sr-only" htmlFor="content-search">
              Search projects, subprojects, and session notes
            </label>
            <input
              id="content-search"
              type="search"
              enterKeyHint="search"
              placeholder="Search your notes"
              value={searchText}
              onChange={(event) => setSearchText(event.target.value)}
            />
            {searchText ? (
              <button className="search-clear btn-icon" type="button" aria-label="Clear search" onClick={() => { setSearchText(""); apply({ ...applied, search: "" }); }}>
                &times;
              </button>
            ) : null}
          </div>
          <button
            className="filter-launcher"
            type="button"
            aria-haspopup="dialog"
            aria-label={`Filters${pills.length ? `, ${pills.length} active` : ""}`}
            onClick={() => {
              setDraft(applied);
              setSheetOpen(true);
            }}
          >
            <Icon icon={faSlidersH} /> <span>Filters</span>
            {pills.length ? <span className="filter-count">{pills.length}</span> : null}
          </button>
          <SegmentedControl
            label="Session dates"
            value={preset}
            options={["All", ...PRESETS, ...(preset === "Custom" ? ["Custom"] : [])].map((label) => ({ value: label, label }))}
            onChange={(value) => {
              if (value === "Custom") return;
              apply({ ...applied, ...(value === "All" ? { start_date: "", end_date: "" } : sessionRange(value)) });
            }}
          />
        </div>
        <SavedViews
          page="sessions"
          current={writeFilters(applied)}
          onApply={(next) => {
            setSearchText(next.get("search") ?? "");
            setParams(next);
          }}
        />

        {filtered ? (
          <div className="journal-filter-line">
            <p className="filter-summary">
              <span className="result-count">{list.isPending ? "…" : total}</span> session{total === 1 ? "" : "s"}
              {totals.data ? <>, <strong className="journal-filter-total">{formatJournalDuration(totals.data.total_minutes)}</strong></> : null}
            </p>
            {applied.search && semanticSearchAvailable() ? (
              <span className="journal-order" role="group" aria-label="Search order">
                {(["newest", "best"] as const).map((order) => (
                  <button key={order} className="btn btn--quiet" type="button" aria-pressed={applied.order === order}
                    onClick={() => { saveSessionOrder(order); apply({ ...applied, order }); }}>
                    {order === "best" ? "Best match" : "Newest"}
                  </button>
                ))}
              </span>
            ) : null}
            {pills.map((pill) => (
              <span key={pill.label} className="filter-pill">
                <span title={`${pill.label}: ${pill.value}`}>{pill.label} <b>{pill.value}</b></span>
                <button className="btn btn--quiet" type="button" aria-label={`Clear ${pill.label} filter`} onClick={() => clearPill(pill.label)}>&times;</button>
              </span>
            ))}
            {pills.length + (applied.search ? 1 : 0) > 1 ? (
              <button
                className="btn btn--quiet filter-clear-all"
                type="button"
                onClick={() => {
                  setSearchText("");
                  setParams(new URLSearchParams());
                }}
              >
                Clear all
              </button>
            ) : null}
          </div>
        ) : null}
      </form>

      <Sheet className="filter-sheet" open={sheetOpen} onClose={() => setSheetOpen(false)} title="Filter sessions">
        <div className="fields">
          <div className="two-up">
            <div className="field">
              <label htmlFor="start_date">Start date</label>
              <input id="start_date" type="date" value={draft.start_date} onChange={(e) => setDraft({ ...draft, start_date: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="end_date">End date</label>
              <input id="end_date" type="date" value={draft.end_date} onChange={(e) => setDraft({ ...draft, end_date: e.target.value })} />
            </div>
          </div>
          <div className="field">
            <label htmlFor="context-filter">Context</label>
            <select id="context-filter" value={draft.context} onChange={(e) => setDraft({ ...draft, context: e.target.value })}>
              <option value="">Active context (header)</option>
              <option value="all">All contexts</option>
              {(contexts.data ?? []).map((ctx) => (
                <option key={ctx.id} value={ctx.id}>
                  {ctx.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="note_snippet">Note contains</label>
            <input id="note_snippet" type="text" placeholder="Note Snippet" value={draft.note_snippet} onChange={(e) => setDraft({ ...draft, note_snippet: e.target.value })} />
          </div>
          {tags.data?.length ? (
            <OptionPicker
              label="Tags"
              options={tags.data.map((t) => ({ id: t.id, label: t.name, color: t.color }))}
              selected={draft.tags}
              onChange={(ids) => setDraft({ ...draft, tags: ids })}
              emptyText="No tags match that search."
            />
          ) : null}
          {projects.data?.length ? (
            <OptionPicker
              label="Projects"
              options={projects.data.map((p) => ({ id: p.id, label: p.name }))}
              selected={draft.projects}
              onChange={(ids) => setDraft({ ...draft, projects: ids })}
              searchPlaceholder="Search projects..."
              mode={draft.projectMode}
              onModeChange={(mode) => setDraft({ ...draft, projectMode: mode })}
            />
          ) : null}
          <div className="sheet-foot">
            <button
              className="btn btn--ghost"
              type="button"
              onClick={() => setDraft({ ...readFilters(new URLSearchParams()), search: applied.search })}
            >
              Clear all
            </button>
            <button className="btn btn--primary" type="button" onClick={() => apply({ ...draft, search: applied.search })}>
              Apply filters
            </button>
          </div>
        </div>
      </Sheet>

      {list.isPending ? (
        <section className="slab">
          <Skeleton lines={6} />
        </section>
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : best ? (
        <section className="session-list" aria-label="Best match sessions">
          <header className="day-head">
            <span className="day-date">Best match</span>
            <span className="muted" role="status">{ordered ? "AI-ordered" : aiOrder.isFetching ? "Ordering with AI…" : ""}</span>
            <span className="day-total">{all.length < total ? `${all.length} of ${total}` : total}</span>
          </header>
          {relatedSummary ? <RelatedSlider summary={relatedSummary} loading={list.isFetching && !list.isFetchingNextPage} /> : null}
          {all.length ? <ul className="band-list">
            {all.map((session) => <SessionBand key={session.id} session={session} showDate search={applied.search} />)}
          </ul> : <Empty>No sessions match these filters.</Empty>}
        </section>
      ) : groups.length ? (
        <section className="session-list" aria-label="Sessions">
          {groups.map((group) => (
            <JournalDay key={group.date} date={group.date} minutes={group.totalMinutes} sessions={group.sessions}>
              {group.sessions.map((session) => (
                <SessionBand key={session.id} session={session} search={applied.search} />
              ))}
            </JournalDay>
          ))}
        </section>
      ) : !related.length ? (
        <section className="slab">
          {pills.length || applied.search ? (
            <Empty>No sessions match these filters.</Empty>
          ) : (
            <Empty>
              No sessions yet. <AppLink href={urls.startTimer()}>Start a timer</AppLink> to begin tracking.
            </Empty>
          )}
        </section>
      ) : null}

      {!best && (related.length || relatedSummary) ? (
        <section className="session-list session-related" aria-label="Related sessions">
          <header className="day-head">
            <span className="day-date">Related</span>
            {relatedSummary ? (
              <span className="day-total">
                {related.length < relatedSummary.count ? `${related.length} of ${relatedSummary.count}` : relatedSummary.count}
              </span>
            ) : null}
          </header>
          {relatedSummary ? (
            <RelatedSlider summary={relatedSummary} loading={list.isFetching && !list.isFetchingNextPage} />
          ) : null}
          {related.length ? (
            <ul className="band-list">
              {related.map((session) => (
                <SessionBand key={session.id} session={session} showDate search={applied.search} />
              ))}
            </ul>
          ) : relatedSummary?.count && list.hasNextPage ? (
            /* One ranked list: related matches follow every direct one. */
            <p className="muted session-related-note">They follow the direct matches. Show more below to reach them.</p>
          ) : null}
        </section>
      ) : null}

      {list.hasNextPage ? (
        <div className="slab-foot">
          <button className="btn btn--ghost btn--block" type="button" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
            {list.isFetchingNextPage ? "Loading…" : `Show more (${all.length} of ${total})`}
          </button>
        </div>
      ) : null}
    </div>
  );
}

function describeFilters(
  state: FilterState,
  lookup: { projects: { id: number; name: string }[]; tags: { id: number; name: string }[]; contexts: { id: number; name: string }[] },
) {
  const names = (ids: number[], items: { id: number; name: string }[]) =>
    ids.map((id) => items.find((item) => item.id === id)?.name ?? `#${id}`).join(", ");
  const pills: { label: string; value: string }[] = [];
  if (state.start_date) pills.push({ label: "From", value: formatJournalDate(state.start_date) });
  if (state.end_date) pills.push({ label: "To", value: formatJournalDate(state.end_date) });
  if (state.context) {
    pills.push({
      label: "Context",
      value: state.context === "all" ? "All" : lookup.contexts.find((c) => String(c.id) === state.context)?.name ?? state.context,
    });
  }
  if (state.note_snippet) pills.push({ label: "Note", value: state.note_snippet });
  if (state.tags.length) pills.push({ label: "Tags", value: names(state.tags, lookup.tags) });
  if (state.projects.length) {
    pills.push({ label: state.projectMode === "include" ? "Only" : "Excluding", value: names(state.projects, lookup.projects) });
  }
  return pills;
}

const PRESETS = ["This week", "Last week", "30 days"];

/* Local calendar dates: Monday-first weeks, or the last 30 days with today. */
function sessionRange(label: string) {
  const end = new Date();
  const start = new Date(end);
  if (label === "30 days") start.setDate(start.getDate() - 29);
  else {
    start.setDate(start.getDate() - ((start.getDay() + 6) % 7) - (label === "Last week" ? 7 : 0));
    if (label === "Last week") {
      end.setTime(start.getTime());
      end.setDate(start.getDate() + 6);
    }
  }
  return { start_date: localDateKey(start), end_date: localDateKey(end) };
}
