import { relatedPill } from "@/features/search/similarity";
import { buildChartQuery, describeFilters, EMPTY_FILTERS, readFilters, writeFilters } from "./filters";

const params = (query: string) => new URLSearchParams(query);

describe("URL <-> filters", () => {
  it("reads the old page's query string", () => {
    const f = readFilters(params("chart_type=treemap&start_date=2026-01-01&end_date=2026-02-01&search=oauth&related=on&project_name=Czech&context=3&tags=1&tags=2&exclude_projects=7"));
    expect(f).toMatchObject({
      chart_type: "treemap",
      start_date: "2026-01-01",
      end_date: "2026-02-01",
      search: "oauth",
      related: true,
      project_name: "Czech",
      context: "3",
      tags: [1, 2],
      projects: [7],
      projectMode: "exclude",
    });
  });

  it("falls back to a pie for an unknown chart type and drops junk ids", () => {
    const f = readFilters(params("chart_type=nonsense&tags=abc&tags=4&include_projects=-1"));
    expect(f.chart_type).toBe("pie");
    expect(f.tags).toEqual([4]);
    expect(f.projects).toEqual([]);
  });

  it("an include list wins and sets the picker mode", () => {
    const f = readFilters(params("include_projects=1,2&exclude_projects=3"));
    expect(f.projects).toEqual([1, 2]);
    expect(f.projectMode).toBe("include");
  });

  it("round-trips, keeping the pie default out of the URL", () => {
    const state = { ...EMPTY_FILTERS, chart_type: "radar" as const, search: "x", related: true, tags: [1, 2], projects: [5], projectMode: "include" as const };
    const text = writeFilters(state).toString();
    expect(text).toContain("chart_type=radar");
    expect(text).toContain("include_projects=5");
    expect(readFilters(params(text))).toEqual(state);
    expect(writeFilters(EMPTY_FILTERS).toString()).toBe("");
  });

  it("only writes related alongside a search", () => {
    expect(writeFilters({ ...EMPTY_FILTERS, related: true }).has("related")).toBe(false);
  });

  it("keeps a related cutoff only for a related search", () => {
    const state = { ...EMPTY_FILTERS, search: "oauth", related: true, similarity: 0.38 };
    expect(writeFilters(state).get("similarity")).toBe("0.38");
    expect(readFilters(writeFilters(state)).similarity).toBe(0.38);
    expect(writeFilters({ ...state, related: false }).has("similarity")).toBe(false);
    expect(readFilters(params("similarity=0.9")).similarity).toBeNull();
    expect(buildChartQuery(state, {}, null).similarity).toBe(0.38);
    expect(buildChartQuery({ ...state, similarity: null }, {}, null).similarity).toBeUndefined();
  });
});

describe("chart API query", () => {
  it("related requests carry related=true, but only with a search", () => {
    const withSearch = buildChartQuery({ ...EMPTY_FILTERS, search: "oauth", related: true }, {}, null);
    expect(withSearch).toMatchObject({ search: "oauth", related: true });
    const without = buildChartQuery({ ...EMPTY_FILTERS, related: true }, {}, null);
    expect(without.related).toBeUndefined();
  });

  it("fills empty dates from the defaults and prefers the URL", () => {
    expect(buildChartQuery(EMPTY_FILTERS, { start: "2026-09-14", end: "2026-10-14" }, null)).toMatchObject({ start_date: "2026-09-14", end_date: "2026-10-14" });
    expect(buildChartQuery({ ...EMPTY_FILTERS, start_date: "2026-01-01" }, { start: "2026-09-14" }, null).start_date).toBe("2026-01-01");
  });

  it("states the context explicitly", () => {
    expect(buildChartQuery(EMPTY_FILTERS, {}, null).context).toBe("all");
    expect(buildChartQuery(EMPTY_FILTERS, {}, 4).context).toBe("4");
    expect(buildChartQuery({ ...EMPTY_FILTERS, context: "all" }, {}, 4).context).toBe("all");
    expect(buildChartQuery({ ...EMPTY_FILTERS, context: "9" }, {}, 4).context).toBe("9");
  });

  it("asks the heatmap for server-side aggregation and splits the project lists", () => {
    expect(buildChartQuery({ ...EMPTY_FILTERS, chart_type: "heatmap" }, {}, null).aggregate).toBe(true);
    const include = buildChartQuery({ ...EMPTY_FILTERS, projects: [1], projectMode: "include" }, {}, null);
    expect(include.include_projects).toEqual([1]);
    expect(include.exclude_projects).toBeUndefined();
  });
});

describe("summary pills", () => {
  const lookup = { projects: [{ id: 1, name: "Czech" }], tags: [{ id: 2, name: "Language" }], contexts: [{ id: 3, name: "Study" }] };

  it("echoes applied filters with names", () => {
    const pills = describeFilters(
      { ...EMPTY_FILTERS, start_date: "2026-01-01", context: "3", tags: [2], projects: [1], projectMode: "include" },
      lookup,
      { available: false, state: null },
    );
    expect(pills.map((p) => `${p.label}:${p.value}`)).toEqual(["From:2026-01-01", "Context:Study", "Tags:Language", "Only:Czech"]);
  });

  it("shows the related pill only for a related search, and flips it when unavailable", () => {
    const filters = { ...EMPTY_FILTERS, search: "oauth", related: true };
    const on = describeFilters(filters, lookup, { available: true, state: "included" });
    expect(on.find((p) => p.value === "related")).toMatchObject({ label: "Including" });
    expect(on.find((p) => p.label === "Closeness")).toMatchObject({ value: "0.45" });
    const strict = describeFilters({ ...filters, similarity: 0.52 }, lookup, { available: true, state: "included" });
    expect(strict.find((p) => p.label === "Closeness")).toMatchObject({ value: "0.52" });
    const off = describeFilters(filters, lookup, { available: true, state: "unavailable" });
    expect(off.find((p) => p.label === "Related")).toMatchObject({ value: "unavailable" });
    expect(describeFilters({ ...filters, related: false }, lookup, { available: true, state: null }).map((p) => p.label)).toEqual(["Search"]);
    expect(describeFilters(filters, lookup, { available: false, state: null }).map((p) => p.label)).toEqual(["Search"]);
    expect(relatedPill("unavailable").title).toMatch(/keyword matches/);
  });
});
