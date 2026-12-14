import { deadline, emptyPlan, metricProgress, planErrors, planPatch, planValues, targetGap } from "./plan";

describe("project plan", () => {
  it("sends only what changed, in API units, and clears with null", () => {
    const before = planValues({ due_date: "2026-12-31", estimate_minutes: 2400, metric: null });
    expect(before.estimate_hours).toBe("40");
    expect(planPatch(before, { ...before })).toEqual({});
    expect(planPatch(before, { ...before, due_date: "", estimate_hours: "1,5" })).toEqual({ due_date: null, estimate_minutes: 90 });
    const metric = { ...emptyPlan, metric_on: true, metric_name: " Weight ", metric_unit: "kg", metric_start: "59", metric_target: "67" };
    expect(planPatch(emptyPlan, metric).metric).toEqual({ name: "Weight", unit: "kg", kind: "latest", start_value: 59, target_value: 67 });
    expect(planErrors({ ...metric, metric_target: "lots" }).metric).toBeTruthy();
  });

  it("measures progress from the start toward the target in either direction", () => {
    expect(metricProgress("latest", 63, 59, 67)).toBe(0.5);
    expect(metricProgress("latest", 80, 90, 70)).toBe(0.5); // losing weight counts
    expect(metricProgress("total", 12_000, 59, 50_000)).toBe(0.24); // totals fill from zero
    expect(metricProgress("latest", 63, 59, null)).toBeNull();
  });

  it("words overshoot as past the target, counting down for targets below the start", () => {
    expect(targetGap("total", 1300, null, 1200, "pages").label).toBe("100 pages past the target 1200 pages");
    expect(targetGap("total", 900, null, 1200, "pages").label).toBe("300 pages to go · target 1200 pages");
    expect(targetGap("latest", 72, 80, 70, "kg").label).toBe("2 kg to go · target 70 kg");
    expect(targetGap("latest", 68, 80, 70, "kg")).toEqual({ label: "2 kg past the target 70 kg", reached: true });
    expect(targetGap("latest", 70, 80, 70, "kg").label).toBe("target reached");
  });

  it("words the deadline relative to today", () => {
    const today = new Date(2026, 11, 3);
    expect(deadline("2026-12-03", today)).toMatchObject({ label: "due today", tone: "soon" });
    expect(deadline("2026-12-14", today)).toMatchObject({ label: "in 11 days", tone: "calm" });
    expect(deadline("2026-12-01", today)).toMatchObject({ label: "2 days late", tone: "late" });
  });
});
