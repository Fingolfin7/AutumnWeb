import { describeMetricWeek, type WeekMetric } from "./metrics";

const row = (over: Partial<WeekMetric>): WeekMetric => ({
  project: { id: 1, name: "Book" },
  metric: "Pages",
  unit: "pages",
  kind: "total",
  current: 90,
  target: 500,
  week_change: 50,
  usual_change: 10,
  previous_changes: [40, 0, 0, 0],
  readings_in_week: 2,
  toward_target: 50,
  remaining: 410,
  needed_per_week: 102.5,
  minutes: 90,
  usual_minutes: 30,
  ...over,
});

describe("weekly metric progress", () => {
  it("words a total's week against its usual and the pace the target needs", () => {
    expect(describeMetricWeek(row({}))).toEqual({
      change: "50 pages added",
      usual: "usually 10 pages a week",
      standing: "410 pages to the target 500 pages",
      pace: { label: "behind pace, needs 102.5 pages a week", onPace: false },
    });
  });

  it("counts a falling weight toward a lower target and words overshoot", () => {
    const weight = row({ kind: "latest", unit: "kg", week_change: -0.8, usual_change: -0.2, toward_target: 0.8, remaining: -1, target: 70, needed_per_week: 0.5 });
    const words = describeMetricWeek(weight);
    expect(words.change).toBe("−0.8 kg this week");
    expect(words.usual).toBe("usually −0.2 kg a week");
    expect(words.standing).toBe("1 kg past the target 70 kg");
    expect(words.pace?.onPace).toBe(true);
    expect(describeMetricWeek(row({ week_change: null })).change).toBe("no readings this week");
  });
});
