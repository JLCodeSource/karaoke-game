// Scores per lyric line (pure: no DOM). Each melody note is assigned to the line it is sung in; a line's score is
// the duration-weighted coverage of its notes (score.js), judged once its last note has ended.

import { DEFAULTS as SCORE, gradeFor, noteEnd, type Grade, type Grades, type Scorer } from "./score.js";
import { activeLineIndex } from "./sync.js";
import type { Line, Note } from "./types.js";

export interface LineJudgement {
  index: number;
  percent: number;
  rating: string;
}

export interface LineRow extends LineJudgement {
  text: string;
  start: number;
  weak: boolean;
}

export interface LineJudge {
  update(t: number): LineJudgement[];
  reset(): void;
}

const LEAD = 0.3; // seconds a note may start before its line's first word
const RATINGS: Record<Grade, string> = { perfect: "Perfect", good: "Great", ok: "OK", miss: "Missed" };

/** "Perfect" / "Great" / "OK" / "Missed" for a 0-100 percentage, on the same thresholds as note grades. */
export const ratingFor = (percent: number, grades: Grades = SCORE.grades): string => RATINGS[gradeFor(percent / 100, grades)];

/** For each line, the indices of the notes sung in it (a note goes to the line active just after it starts). */
export function linesOfNotes(notes: readonly Note[], lines: readonly { start: number }[]): number[][] {
  const out: number[][] = lines.map(() => []);
  notes.forEach((n, i) => {
    const line = activeLineIndex(lines, n.start + LEAD);
    out[Math.max(0, line)]?.push(i);
  });
  return out;
}

/** When the last of these notes is over, or null for none. */
export function latestEnd(notes: readonly Note[], noteIdxs: readonly number[]): number | null {
  const ends = noteIdxs.flatMap((i) => {
    const note = notes[i];
    return note ? [noteEnd(note)] : [];
  });
  return ends.length ? Math.max(...ends) : null;
}

export function percentOf(noteIdxs: readonly number[], notes: readonly Note[], scorer: Scorer): number {
  let total = 0;
  let hit = 0;
  for (const i of noteIdxs) {
    const duration = notes[i]?.duration ?? 0;
    total += duration;
    hit += scorer.noteResult(i).coverage * duration;
  }
  return total > 0 ? Math.round((100 * hit) / total) : 0;
}

/** Judges each line as playback passes its last note; update(t) returns the lines finished since the last call. */
export function createLineJudge(lines: readonly { start: number }[], notes: readonly Note[], scorer: Scorer): LineJudge {
  const members = linesOfNotes(notes, lines);
  const ends = members.map((idxs) => latestEnd(notes, idxs));
  const judged = new Set<number>();
  return {
    update(t: number) {
      const time = t - scorer.options.latency;
      for (const i of judged) if (time < (ends[i] ?? Infinity)) judged.delete(i); // a seek back: judge it again later
      const done: LineJudgement[] = [];
      ends.forEach((end, i) => {
        if (end === null || judged.has(i) || time < end) return;
        judged.add(i);
        const percent = percentOf(members[i] ?? [], notes, scorer);
        done.push({ index: i, percent, rating: ratingFor(percent, scorer.options.grades) });
      });
      return done;
    },
    reset: () => judged.clear(),
  };
}

/** Every line with notes: text, percentage, rating, and `weak` for the lowest few that were not perfect. */
export function breakdown(lines: readonly Line[], notes: readonly Note[], scorer: Scorer, { weakest = 3 }: { weakest?: number } = {}): LineRow[] {
  const members = linesOfNotes(notes, lines);
  const rows: LineRow[] = [];
  members.forEach((idxs, i) => {
    if (!idxs.length) return;
    const percent = percentOf(idxs, notes, scorer);
    rows.push({ index: i, text: lines[i]?.text ?? "", start: lines[i]?.start ?? 0, percent, rating: ratingFor(percent, scorer.options.grades), weak: false });
  });
  const perfect = scorer.options.grades.perfect * 100;
  [...rows]
    .filter((r) => r.percent < perfect)
    .sort((a, b) => a.percent - b.percent || a.index - b.index)
    .slice(0, weakest)
    .forEach((r) => (r.weak = true));
  return rows;
}
