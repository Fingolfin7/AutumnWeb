import { describe, expect, it } from "vitest";
import { buildLanes } from "./lanes";

const row = (date: string, series: string, hours: number) => ({ date, series, hours });

describe("buildLanes", () => {
  it("buckets by week in a short span, orders lanes by first activity, one scale for all", () => {
    const model = buildLanes(
      [row("2026-03-04", "Late", 1), row("2026-03-05", "Late", 3), row("2026-03-03", "Early", 2), row("2026-03-17", "Early", 8)],
      { subprojects: false },
    )!;
    expect(model.bucket).toBe("week");
    expect(model.buckets).toEqual(["2026-03-02", "2026-03-09", "2026-03-16"]);
    expect(model.lanes.map((lane) => lane.name)).toEqual(["Early", "Late"]); // same first week: bigger total first
    expect(model.lanes[0]!.cells).toEqual([{ index: 0, hours: 2 }, { index: 2, hours: 8 }]);
    expect(model.lanes[1]!.cells).toEqual([{ index: 0, hours: 4 }]); // days of one week summed
    expect(model.max).toBe(8);
  });

  it("goes monthly past six months, colours projects by rank, and is null with nothing worked", () => {
    const model = buildLanes([row("2026-01-10", "A", 1), row("2026-11-02", "B", 5), row("2026-01-02", "Z", 0)], { subprojects: false })!;
    expect(model.bucket).toBe("month");
    expect(model.buckets).toHaveLength(11);
    expect(model.lanes.map((lane) => lane.name)).toEqual(["A", "B"]);
    expect(model.lanes[1]!.color).not.toBe(model.lanes[0]!.color); // B (5 h) ranks first, A second
    expect(buildLanes([row("2026-01-02", "Z", 0)], { subprojects: false })).toBeNull();
  });
});
