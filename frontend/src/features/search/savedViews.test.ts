import { deleteView, matchingView, resetSavedViewsForTests, saveView, savedViews, viewForPage, viewQuery } from "./savedViews";

beforeEach(() => {
  window.localStorage.clear();
  resetSavedViewsForTests();
});

describe("saved filter views", () => {
  it("stores the shared filters once, whichever list spelling a page used", () => {
    const fromCharts = new URLSearchParams("chart_type=pie&search=gym&related=on&tags=2&tags=5&include_projects=7");
    const fromSessions = new URLSearchParams("search=gym&tags=2,5&include_projects=7");
    expect(viewQuery(fromCharts, "charts")).toBe(viewQuery(fromSessions, "sessions"));
    expect(viewQuery(fromCharts, "charts")).not.toContain("chart_type");
  });

  it("opens on another page with only what that page uses, and says what it left out", () => {
    const view = saveView(" Training ", new URLSearchParams("start_date=2026-11-01&note_snippet=squat&context=3"), "sessions");
    expect(view.name).toBe("Training");
    const charts = viewForPage(view, "charts");
    expect(charts.params.toString()).toBe("context=3&start_date=2026-11-01");
    expect(charts.unused).toEqual(["note filter"]);
    expect(viewForPage(view, "insights").unused).toEqual([]);
    expect(matchingView(savedViews(), charts.params, "charts")?.id).toBe(view.id);
  });

  it("replaces a view saved under the same name and deletes by id", () => {
    saveView("Week", new URLSearchParams("start_date=2026-11-01"), "charts");
    const second = saveView("week", new URLSearchParams("start_date=2026-11-08"), "charts");
    expect(savedViews().map((v) => v.query)).toEqual(["start_date=2026-11-08"]);
    deleteView(second.id);
    expect(savedViews()).toEqual([]);
  });
});
