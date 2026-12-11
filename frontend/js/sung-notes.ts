// Which melody notes are somebody's to sing (pure: no DOM). The notes come from the whole vocal stem, so intros,
// solos and outros have notes too (bleed, ad libs, an instrument left in); where the lyrics are timed, only the notes
// in a sung line are drawn and scored.

import { noteEnd } from "./score.js";
import type { Line, Note } from "./types.js";

/** Seconds a note may start before a line, or end after it, and still belong to it. */
export const LINE_MARGIN = 0.5;

/** The longest a line is taken to be sung: this many seconds, or a second a word if that is more. A lyric file with no
 * end stamps gives a line the whole break after it. */
export const LINE_SECONDS = 8;

/** When the singing of a line is over: its end, unless that is further off than its words take to sing. */
const sungEnd = (line: Line): number => Math.min(line.end, line.start + Math.max(LINE_SECONDS, line.text.trim().split(/\s+/).length));

/**
 * The notes sung in a line of timed lyrics, `offset` seconds being how much later than their stamps the lines are
 * heard. Every note, for a song whose lyrics are not timed, that has none, or whose lines hold no note at all.
 */
export function sungNotes(notes: readonly Note[], lines: readonly Line[], { timed, offset = 0 }: { timed: boolean; offset?: number }): Note[] {
  if (!timed || lines.length === 0) return [...notes];
  // each line's span as heard, worked out once rather than once per note
  const spans = lines.map((line) => ({ from: line.start + offset - LINE_MARGIN, to: sungEnd(line) + offset + LINE_MARGIN }));
  const sung = notes.filter((n) => spans.some(({ from, to }) => n.start < to && noteEnd(n) > from));
  return sung.length ? sung : [...notes]; // lines with no note in any of them are timed to something else
}
