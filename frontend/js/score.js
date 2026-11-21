// Scoring engine (pure: no DOM, no audio). Compares sung pitch samples with the melody notes.
//
// A sample is (t, midi): the singer's pitch as a fractional MIDI number at song time t, or null when nothing
// voiced was detected. Each sample stands for the time since the previous one (capped by maxStep), and counts as
// a hit when it is within `tolerance` semitones of the note it falls in. With `octaveForgiving` a sample may be any
// number of octaves away (people sing a melody in the octave that suits their voice). A note's coverage is the
// fraction of its duration that was hit; the score is the hit time over the time that has elapsed so far, 0-100.

export const DEFAULTS = {
  tolerance: 1.0, // semitones either side of the note counted as a hit
  octaveForgiving: true,
  maxStep: 0.1, // seconds one sample may represent
  latency: 0, // seconds the singer lags the backing track (see calibration.js); samples are shifted back by it
  grades: { perfect: 0.85, good: 0.6, ok: 0.35 }, // minimum coverage for each grade; below ok is a miss
};

const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];

export const hzToMidi = (hz) => (hz > 0 ? 69 + 12 * Math.log2(hz / 440) : null);
export const midiName = (m) => `${NAMES[((Math.round(m) % 12) + 12) % 12]}${Math.floor(Math.round(m) / 12) - 1}`;

/** Signed distance in semitones from `note` to `midi`; folded into [-6, 6) when octaves are forgiven. */
export function pitchError(midi, note, octaveForgiving = true) {
  const d = midi - note;
  return octaveForgiving ? d - 12 * Math.round(d / 12) : d;
}

/** Grade for a coverage between 0 and 1. */
export function gradeFor(coverage, grades = DEFAULTS.grades) {
  if (coverage >= grades.perfect) return "perfect";
  if (coverage >= grades.good) return "good";
  if (coverage >= grades.ok) return "ok";
  return "miss";
}

/** Index of the last note starting at or before t whose window contains t; -1 if none. Notes sorted by start. */
export function noteAt(notes, t) {
  let lo = 0;
  let hi = notes.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (notes[mid].start <= t) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  // overlapping notes: walk back a little to find one that still covers t
  for (let i = found; i >= 0 && i > found - 4; i--) if (t < notes[i].start + notes[i].duration) return i;
  return -1;
}

export function createScorer(notes, options = {}) {
  const opt = { ...DEFAULTS, ...options, grades: { ...DEFAULTS.grades, ...options.grades } };
  const stats = notes.map(() => ({ hit: 0, voiced: 0, errSum: 0 }));
  let lastT = null;
  let streak = 0;
  let bestStreak = 0;
  let scored = -1; // highest note index whose streak contribution has been counted

  const coverage = (i) => (notes[i].duration > 0 ? Math.min(1, stats[i].hit / notes[i].duration) : 0);

  function settle(upTo) {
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
    addSample(t, midi) {
      const time = t - opt.latency;
      const step = lastT === null || time <= lastT ? 0 : Math.min(time - lastT, opt.maxStep);
      lastT = time;
      const i = noteAt(notes, time);
      if (i < 0) return null;
      settle(i);
      const target = notes[i].pitch;
      if (midi === null || midi === undefined || Number.isNaN(midi)) return { note: i, hit: false, target };
      const err = pitchError(midi, notes[i].pitch, opt.octaveForgiving);
      const hit = Math.abs(err) <= opt.tolerance;
      stats[i].voiced += step;
      stats[i].errSum += Math.abs(err) * step;
      if (hit) stats[i].hit += step;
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
    forget(indices) {
      for (const i of indices) if (stats[i]) Object.assign(stats[i], { hit: 0, voiced: 0, errSum: 0 });
    },
    noteResult(i) {
      const c = coverage(i);
      const s = stats[i];
      return { coverage: c, grade: gradeFor(c, opt.grades), meanError: s.voiced > 0 ? s.errSum / s.voiced : null };
    },
    /** Grade of every note (for colouring the roll). Notes not reached yet are "pending". */
    grades(t) {
      const time = t - opt.latency;
      return notes.map((n, i) => (time < n.start + n.duration && !stats[i].hit ? "pending" : gradeFor(coverage(i), opt.grades)));
    },
    /** Score 0-100 over the part of the melody that has played up to time t (the whole melody if t is omitted). */
    summary(t = Infinity) {
      const time = t - opt.latency;
      let hit = 0;
      let elapsed = 0;
      let notesDone = 0;
      const counts = { perfect: 0, good: 0, ok: 0, miss: 0 };
      notes.forEach((n, i) => {
        const e = Math.max(0, Math.min(time - n.start, n.duration));
        if (e <= 0) return;
        elapsed += e;
        hit += Math.min(stats[i].hit, e);
        if (time >= n.start + n.duration) {
          notesDone += 1;
          counts[gradeFor(coverage(i), opt.grades)] += 1;
        }
      });
      // only notes that have finished: settling later ones early would count them as misses and break the streak
      let finished = 0;
      while (finished < notes.length && time >= notes[finished].start + notes[finished].duration) finished += 1;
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
