import { halves, midpoint } from "./SplitSession";

describe("splitting a session", () => {
  const session = { start: "2026-11-02T09:00:00Z", end: "2026-11-02T12:00:00Z" };

  it("offers the middle and sizes each half", () => {
    expect(new Date(midpoint(session)).toISOString()).toBe("2026-11-02T10:30:00.000Z");
    expect(halves(session, "2026-11-02T11:15:00Z")).toEqual([135, 45]);
  });

  it("refuses a moment outside the session", () => {
    expect(halves(session, "2026-11-02T09:00:00Z")).toBeNull();
    expect(halves(session, "2026-11-02T13:00:00Z")).toBeNull();
  });
});
