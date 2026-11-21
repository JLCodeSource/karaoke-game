// Scores per lyric line (pure: no DOM). Each melody note is assigned to the line it is sung in; a line's score is
// the duration-weighted coverage of its notes (score.js), judged once its last note has ended.

import { DEFAULTS as SCORE, gradeFor } from "./score.js";
import { activeLineIndex } from "./sync.js";

export const LEAD = 0.3; // seconds a note may start before its line's first word
const RATINGS = { perfect: "Perfect", good: "Great", ok: "OK", miss: "Missed" };

/** "Perfect" / "Great" / "OK" / "Missed" for a 0-100 percentage, on the same thresholds as note grades. */
export const ratingFor = (percent, grades = SCORE.grades) => RATINGS[gradeFor(percent / 100, grades)];

/** For each line, the indices of the notes sung in it (a note goes to the line active just after it starts). */
export function linesOfNotes(notes, lines) {
  const out = lines.map(() => []);
  notes.forEach((n, i) => {
    const line = activeLineIndex(lines, n.start + LEAD);
    out[Math.max(0, line)]?.push(i);
  });
  return out;
}

export function percentOf(noteIdxs, notes, scorer) {
  let total = 0;
  let hit = 0;
  for (const i of noteIdxs) {
    total += notes[i].duration;
    hit += scorer.noteResult(i).coverage * notes[i].duration;
  }
  return total > 0 ? Math.round((100 * hit) / total) : 0;
}

/** Judges each line as playback passes its last note; update(t) returns the lines finished since the last call. */
export function createLineJudge(lines, notes, scorer) {
  const members = linesOfNotes(notes, lines);
  const ends = members.map((idxs) => (idxs.length ? Math.max(...idxs.map((i) => notes[i].start + notes[i].duration)) : null));
  const judged = new Set();
  return {
    update(t) {
      const time = t - scorer.options.latency;
      for (const i of judged) if (time < ends[i]) judged.delete(i); // a seek back: judge it again later
      const done = [];
      ends.forEach((end, i) => {
        if (end === null || judged.has(i) || time < end) return;
        judged.add(i);
        const percent = percentOf(members[i], notes, scorer);
        done.push({ index: i, percent, rating: ratingFor(percent, scorer.options.grades) });
      });
      return done;
    },
    reset: () => judged.clear(),
  };
}

/** Every line with notes: text, percentage, rating, and `weak` for the lowest few that were not perfect. */
export function breakdown(lines, notes, scorer, { weakest = 3 } = {}) {
  const members = linesOfNotes(notes, lines);
  const rows = [];
  members.forEach((idxs, i) => {
    if (!idxs.length) return;
    const percent = percentOf(idxs, notes, scorer);
    rows.push({ index: i, text: lines[i].text, start: lines[i].start, percent, rating: ratingFor(percent, scorer.options.grades), weak: false });
  });
  const perfect = scorer.options.grades.perfect * 100;
  [...rows]
    .filter((r) => r.percent < perfect)
    .sort((a, b) => a.percent - b.percent || a.index - b.index)
    .slice(0, weakest)
    .forEach((r) => (r.weak = true));
  return rows;
}
