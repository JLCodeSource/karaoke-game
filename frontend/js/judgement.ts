// Per-note judgements (pure: no DOM). As a note ends it is called Perfect, Great, Good or Miss from two things the
// scorer (score.ts) already measures: how close the singer's pitch was (the note's mean error, in semitones) and
// how much of the note they held (its coverage, 0-1).
//
// Both windows follow the scorer's own options, so the judgements follow the difficulty the scorer is set to:
//  * pitch: the scorer's `tolerance` (the semitones counted as a hit) times a fraction per judgement, so a wider
//    tolerance gives wider windows;
//  * coverage: the scorer's grade thresholds (Perfect asks what a "perfect" note grade asks, Great what "good"
//    asks, Good what "ok" asks), so easier thresholds give easier judgements.
// A judgement needs both. The best judgement whose pitch window and coverage are both met wins; none is a Miss.
// Every boundary is inclusive.

import type { Grades, Scorer } from "./score.js";
import type { Note } from "./types.js";

export type Judgement = "perfect" | "great" | "good" | "miss";

/** Best first. */
export const JUDGEMENTS: readonly Judgement[] = ["perfect", "great", "good", "miss"];

/** The most a judgement tolerates of the mean pitch error, as a fraction of the scorer's tolerance. */
export const PITCH_WINDOWS: Readonly<Record<Exclude<Judgement, "miss">, number>> = {
  perfect: 0.25, // a quarter of the tolerance: a quarter of a semitone at the default
  great: 0.5,
  good: 1, // the tolerance itself
};

/** The scorer grade whose minimum coverage each judgement asks for. */
const COVERAGE_GRADE: Readonly<Record<Exclude<Judgement, "miss">, keyof Grades>> = {
  perfect: "perfect",
  great: "good",
  good: "ok",
};

/** The scorer settings the judgements follow: its tolerance and grade thresholds (`scorer.options`). */
export interface JudgementOptions {
  tolerance: number;
  grades: Grades;
}

/** What the scorer knows about a finished note (`scorer.noteResult`). */
export interface NoteMeasure {
  coverage: number;
  meanError: number | null;
}

/** The judgement for a note; a note the singer never voiced (no mean error) is a Miss. */
export function judgeNote({ coverage, meanError }: NoteMeasure, { tolerance, grades }: JudgementOptions): Judgement {
  if (meanError === null) return "miss";
  for (const judgement of ["perfect", "great", "good"] as const) {
    if (meanError <= PITCH_WINDOWS[judgement] * tolerance && coverage >= grades[COVERAGE_GRADE[judgement]]) return judgement;
  }
  return "miss";
}

/** How many notes got each judgement. */
export type Tally = Record<Judgement, number>;

/** A note that has just ended, with its judgement. */
export interface NoteJudgement {
  index: number;
  judgement: Judgement;
}

export interface JudgementTracker {
  update(t: number): NoteJudgement[];
  reset(): void;
}

// Stubs: filled in by the next commit.
export const emptyTally = (): Tally => ({ perfect: 0, great: 0, good: 0, miss: 0 });
export function tallyJudgements(_notes: readonly Note[], _scorer: Scorer, _t = Infinity): Tally {
  return emptyTally();
}
export function createJudgementTracker(_notes: readonly Note[], _scorer: Scorer): JudgementTracker {
  return { update: () => [], reset: () => {} };
}
