import { hoursShown, placeBlocks } from "./agenda";

const block = (key: string, from: number, to: number) => ({ key, from, to }) as Parameters<typeof placeBlocks>[0][number];

it("puts overlapping sessions side by side and gives the rest the full width", () => {
  const placed = placeBlocks([block("late", 600, 660), block("a", 540, 600), block("b", 570, 590), block("c", 592, 599)]);
  expect(placed.map((item) => [item.key, item.column, item.columns])).toEqual([
    ["a", 0, 2],
    ["b", 1, 2],
    ["c", 1, 2],
    ["late", 0, 1],
  ]);
});

it("shows at least eight hours, inside the day", () => {
  expect(hoursShown(new Map([["d", placeBlocks([block("a", 1380, 1430)])]]), null)).toEqual([16, 24]);
  expect(hoursShown(new Map([["d", placeBlocks([block("a", 10, 40)])]]), null)).toEqual([0, 8]);
});
