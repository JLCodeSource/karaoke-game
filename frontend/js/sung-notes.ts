// Which melody notes are somebody's to sing (pure: no DOM). The notes come from the whole vocal stem, so intros,
// solos and outros have notes too (bleed, ad libs, an instrument left in); where the lyrics are timed, only the notes
// in a sung line are drawn and scored.

import { noteEnd } from "./score.js";
import type { Line, Note } from "./types.js";

/** Seconds a note may start before a line, or end after it, and still belong to it. */
export const LINE_MARGIN = 0.5;

/**
 * The notes sung in a line of timed lyrics, `offset` seconds being how much later than their stamps the lines are
 * heard. Every note, for a song whose lyrics are not timed, that has none, or whose lines hold no note at all.
 */
export function sungNotes(notes: readonly Note[], lines: readonly Line[], { timed, offset = 0 }: { timed: boolean; offset?: number }): Note[] {
  if (!timed || lines.length === 0) return [...notes];
  const sung = notes.filter((n) => lines.some((line) => n.start < line.end + offset + LINE_MARGIN && noteEnd(n) > line.start + offset - LINE_MARGIN));
  return sung.length ? sung : [...notes]; // lines with no note in any of them are timed to something else
}
