// Scoring engine (pure: no DOM, no audio). Compares sung pitch samples with the melody notes.
//
// A sample is (t, midi): the singer's pitch as a fractional MIDI number at song time t, or null when nothing
// voiced was detected. Each sample stands for the time since the previous one (capped by maxStep), and counts as
// a hit when it is within `tolerance` semitones of the note it falls in. With `octaveForgiving` a sample may be any
// number of octaves away (people sing a melody in the octave that suits their voice). A note's coverage is the
// fraction of its duration that was hit; the score is the hit time over the time that has elapsed so far, 0-100.

import type { Note } from "./types.js";

export type Grade = "perfect" | "good" | "ok" | "miss";
/** Minimum coverage for each grade. */
export interface Grades {
  perfect: number;
  good: number;
  ok: number;
}

export interface ScoreOptions {
  tolerance: number;
  octaveForgiving: boolean;
  maxStep: number;
  latency: number;
  grades: Grades;
}

/** What createScorer accepts: any option may be left out (and so may any grade threshold). */
export type ScoreOptionsInput = Partial<Omit<ScoreOptions, "grades">> & { grades?: Partial<Grades> };

/** What addSample reports for the sample it was given; null when no note is sounding. */
export interface SampleResult {
  note: number;
  hit: boolean;
  target: number;
  error?: number;
}

export interface NoteResult {
  coverage: number;
  grade: Grade;
  meanError: number | null;
}

export interface Summary {
  score: number;
  notesDone: number;
  counts: Record<Grade, number>;
  bestStreak: number;
}

/** The results' counts line: how many notes earned each grade, and the longest run without a miss. */
export const formatCounts = ({ counts, bestStreak }: Summary): string =>
  `${counts.perfect} perfect, ${counts.good} good, ${counts.ok} ok, ${counts.miss} missed - longest streak ${bestStreak}`;

export interface Scorer {
  options: ScoreOptions;
  addSample(t: number, midi: number | null | undefined): SampleResult | null;
  reset(): void;
  forget(indices: Iterable<number>): void;
  noteResult(i: number): NoteResult;
  grades(t: number): (Grade | "pending")[];
  summary(t?: number): Summary;
}

interface Stat {
  hit: number;
  voiced: number;
  errSum: number;
}

export const DEFAULTS: ScoreOptions = {
  tolerance: 1.0, // semitones either side of the note counted as a hit
  octaveForgiving: true,
  maxStep: 0.1, // seconds one sample may represent
  latency: 0, // seconds the singer lags the backing track (see calibration.js); samples are shifted back by it
  grades: { perfect: 0.85, good: 0.6, ok: 0.35 }, // minimum coverage for each grade; below ok is a miss
};

const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];

export const hzToMidi = (hz: number): number | null => (hz > 0 ? 69 + 12 * Math.log2(hz / 440) : null);
export const midiName = (m: number): string => `${NAMES[((Math.round(m) % 12) + 12) % 12] ?? "?"}${Math.floor(Math.round(m) / 12) - 1}`;

/** The song time at which a note is over. */
export const noteEnd = (note: Note): number => note.start + note.duration;

/** Signed distance in semitones from `note` to `midi`; folded into [-6, 6) when octaves are forgiven. */
export function pitchError(midi: number, note: number, octaveForgiving = true): number {
  const d = midi - note;
  return octaveForgiving ? d - 12 * Math.round(d / 12) : d;
}

/** Grade for a coverage between 0 and 1. */
export function gradeFor(coverage: number, grades: Grades = DEFAULTS.grades): Grade {
  if (coverage >= grades.perfect) return "perfect";
  if (coverage >= grades.good) return "good";
  if (coverage >= grades.ok) return "ok";
  return "miss";
}

/** Index of the last note starting at or before t whose window contains t; -1 if none. Notes sorted by start. */
export function noteAt(notes: readonly Note[], t: number): number {
  let lo = 0;
  let hi = notes.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if ((notes[mid]?.start ?? Infinity) <= t) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  // overlapping notes: walk back a little to find one that still covers t
  for (let i = found; i >= 0 && i > found - 4; i--) {
    const n = notes[i];
    if (n && t < n.start + n.duration) return i;
  }
  return -1;
}

export function createScorer(notes: readonly Note[], options: ScoreOptionsInput = {}): Scorer {
  const opt: ScoreOptions = { ...DEFAULTS, ...options, grades: { ...DEFAULTS.grades, ...options.grades } };
  const stats: Stat[] = notes.map(() => ({ hit: 0, voiced: 0, errSum: 0 }));
  const statOf = (i: number): Stat => {
    const s = stats[i];
    if (!s) throw new RangeError(`no note ${i}`);
    return s;
  };
  const noteOf = (i: number): Note => {
    const n = notes[i];
    if (!n) throw new RangeError(`no note ${i}`);
    return n;
  };
  let lastT: number | null = null;
  let streak = 0;
  let bestStreak = 0;
  let scored = -1; // highest note index whose streak contribution has been counted

  const coverage = (i: number): number => (noteOf(i).duration > 0 ? Math.min(1, statOf(i).hit / noteOf(i).duration) : 0);

  function settle(upTo: number): void {
    for (let i = scored + 1; i < upTo; i++) {
      const g = gradeFor(coverage(i), opt.grades);
      streak = g === "miss" ? 0 : streak + 1;
      bestStreak = Math.max(bestStreak, streak);
      scored = i;
    }
  }

  return {
    options: opt,
    /** Feed one pitch sample. Samples must come in time order; going back in time (a seek) restarts the step. */
    addSample(t: number, midi: number | null | undefined) {
      const time = t - opt.latency;
      const step = lastT === null || time <= lastT ? 0 : Math.min(time - lastT, opt.maxStep);
      lastT = time;
      const i = noteAt(notes, time);
      if (i < 0) return null;
      settle(i);
      const target = noteOf(i).pitch;
      if (midi === null || midi === undefined || Number.isNaN(midi)) return { note: i, hit: false, target };
      const err = pitchError(midi, target, opt.octaveForgiving);
      const hit = Math.abs(err) <= opt.tolerance;
      const s = statOf(i);
      s.voiced += step;
      s.errSum += Math.abs(err) * step;
      if (hit) s.hit += step;
      return { note: i, hit, error: err, target };
    },
    reset() {
      for (const s of stats) Object.assign(s, { hit: 0, voiced: 0, errSum: 0 });
      lastT = null;
      streak = 0;
      bestStreak = 0;
      scored = -1;
    },
    /** Clear what was sung on some notes (a practice loop going round again); the streak is left alone. */
    forget(indices: Iterable<number>) {
      for (const i of indices) {
        const s = stats[i];
        if (s) Object.assign(s, { hit: 0, voiced: 0, errSum: 0 });
      }
    },
    noteResult(i: number) {
      const c = coverage(i);
      const s = statOf(i);
      return { coverage: c, grade: gradeFor(c, opt.grades), meanError: s.voiced > 0 ? s.errSum / s.voiced : null };
    },
    /** Grade of every note (for colouring the roll). Notes not reached yet are "pending". */
    grades(t: number) {
      const time = t - opt.latency;
      return notes.map((n, i): Grade | "pending" => (time < n.start + n.duration && !statOf(i).hit ? "pending" : gradeFor(coverage(i), opt.grades)));
    },
    /** Score 0-100 over the part of the melody that has played up to time t (the whole melody if t is omitted). */
    summary(t = Infinity) {
      const time = t - opt.latency;
      let hit = 0;
      let elapsed = 0;
      let notesDone = 0;
      const counts: Record<Grade, number> = { perfect: 0, good: 0, ok: 0, miss: 0 };
      notes.forEach((n, i) => {
        const e = Math.max(0, Math.min(time - n.start, n.duration));
        if (e <= 0) return;
        elapsed += e;
        hit += Math.min(statOf(i).hit, e);
        if (time >= n.start + n.duration) {
          notesDone += 1;
          counts[gradeFor(coverage(i), opt.grades)] += 1;
        }
      });
      // only notes that have finished: settling later ones early would count them as misses and break the streak
      let finished = 0;
      while (finished < notes.length && time >= noteOf(finished).start + noteOf(finished).duration) finished += 1;
      settle(finished);
      return {
        score: elapsed > 0 ? Math.round((100 * hit) / elapsed) : 0,
        notesDone,
        counts,
        bestStreak,
      };
    },
  };
}
