import { expect, test } from "vitest";
import { hasWholeLines, joinUnsentNote } from "./unsentStops";

test("a shorter note inside a longer line is still recoverable", () => {
  expect(hasWholeLines("it's ok now", "ok")).toBe(false);
  expect(joinUnsentNote("it's ok now", "ok")).toBe("it's ok now\n\nok");
});

test("a note already there as whole lines changes nothing", () => {
  expect(joinUnsentNote("warm-up\n\nscales", "scales")).toBe("warm-up\n\nscales");
  expect(joinUnsentNote("scales", "  scales ")).toBe("scales");
});

test("a note that extends the session's note replaces it", () => {
  expect(joinUnsentNote("warm-up", "warm-up\nscales")).toBe("warm-up\nscales");
  expect(joinUnsentNote("", "scales")).toBe("scales");
});
