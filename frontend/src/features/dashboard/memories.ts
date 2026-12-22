import type { MemoryDay } from "./api";

type Session = MemoryDay["sessions"][number];
const noteLength = (session: Session) => session.note?.trim().length ?? 0;
const longestNote = (day: MemoryDay) => Math.max(0, ...day.sessions.map(noteLength));

/** The day to open on: the one with the most to read, the latest on a tie. */
export function openingDay(days: MemoryDay[]): MemoryDay | undefined {
  return days.reduce<MemoryDay | undefined>((best, day) => (!best || longestNote(day) > longestNote(best) ? day : best), undefined);
}

/** The session shown before the rest of its day: the one with the most written. */
export const highlight = (day: MemoryDay): Session =>
  day.sessions.reduce((best, session) => (noteLength(session) > noteLength(best) ? session : best));

const WORDS = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];
export const yearsAgo = (years: number) => `${WORDS[years] ?? years} ${years === 1 ? "year" : "years"} ago`;
