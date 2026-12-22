import { expect, test } from "vitest";
import type { MemoryDay } from "./api";
import { highlight, openingDay, yearsAgo } from "./memories";

const day = (date: string, notes: string[]) =>
  ({ date, total_minutes: 60, sessions: notes.map((note, id) => ({ id, note })) }) as unknown as MemoryDay;

test("opens on the day with the most to read, the latest on a tie", () => {
  const days = [day("2025-12-22", ["short"]), day("2024-12-22", ["", "a much longer entry"]), day("2023-12-22", ["short"])];
  expect(openingDay(days)?.date).toBe("2024-12-22");
  expect(openingDay([days[0]!, days[2]!])?.date).toBe("2025-12-22");
  expect(openingDay([])).toBeUndefined();
});

test("shows the session with the most written first", () => {
  expect(highlight(day("2025-12-22", ["aa", "aaaa", "aaa"])).id).toBe(1);
  expect(highlight(day("2025-12-22", ["", ""])).id).toBe(0);
});

test("counts the years in words", () => {
  expect([1, 4, 12].map(yearsAgo)).toEqual(["One year ago", "Four years ago", "12 years ago"]);
});
