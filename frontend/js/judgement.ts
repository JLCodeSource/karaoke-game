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

/** The judgements that count as a hit, best first (everything but Miss). */
const HITS = ["perfect", "great", "good"] as const;

/** What the player shows for each judgement. */
export const JUDGEMENT_LABELS: Readonly<Record<Judgement, string>> = { perfect: "Perfect", great: "Great", good: "Good", miss: "Miss" };

/** "Perfect 3 · Great 2 · Good 1 · Miss 0". */
export const formatTally = (tally: Tally): string => JUDGEMENTS.map((j) => `${JUDGEMENT_LABELS[j]} ${tally[j]}`).join(" · ");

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
  for (const judgement of HITS) {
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

export const emptyTally = (): Tally => ({ perfect: 0, great: 0, good: 0, miss: 0 });

/** Song time t as the scorer hears it: the singer's own latency is taken off. */
const heardAt = (t: number, scorer: Scorer): number => t - scorer.options.latency;
const hasEnded = (note: Note, t: number, scorer: Scorer): boolean => heardAt(t, scorer) >= note.start + note.duration;
const judgementOf = (scorer: Scorer, i: number): Judgement => judgeNote(scorer.noteResult(i), scorer.options);

/** The judgement of each note that has ended by song time t, in note order (every note if t is omitted). */
export function judgementsUpTo(notes: readonly Note[], scorer: Scorer, t = Infinity): Judgement[] {
  const judgements: Judgement[] = [];
  notes.forEach((note, i) => {
    if (hasEnded(note, t, scorer)) judgements.push(judgementOf(scorer, i));
  });
  return judgements;
}

/** How many of the notes that have ended by song time t got each judgement (every note if t is omitted). */
export function tallyJudgements(notes: readonly Note[], scorer: Scorer, t = Infinity): Tally {
  const tally = emptyTally();
  for (const judgement of judgementsUpTo(notes, scorer, t)) tally[judgement] += 1;
  return tally;
}

/** Reports each note as playback passes its end: update(t) returns the notes that ended since the last call. */
export function createJudgementTracker(notes: readonly Note[], scorer: Scorer): JudgementTracker {
  const judged = new Set<number>();
  return {
    update(t: number) {
      const done: NoteJudgement[] = [];
      notes.forEach((note, i) => {
        if (!hasEnded(note, t, scorer)) judged.delete(i); // a seek back: judge it again when it ends again
        else if (!judged.has(i)) {
          judged.add(i);
          done.push({ index: i, judgement: judgementOf(scorer, i) });
        }
      });
      return done;
    },
    reset: () => judged.clear(),
  };
}
