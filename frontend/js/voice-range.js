// Your singing range and the key that suits it (pure). The range comes from holding your lowest and highest
// comfortable notes for a few seconds; a song's range is its notes without the outer 5%. A suggested shift is the
// smallest one that puts the song inside your range, counting singing an octave lower or higher as fitting (the
// scoring forgives octaves too).

import { MAX_SHIFT } from "./key.js";

const KEY = "voiceRange";
const SETTLE_FRAMES = 2; // the first frames of a held note wobble
const MIN_FRAMES = 3;
const TRIM = 0.05;

const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

/** The note held over some pitch frames (MIDI or null), rounded to a semitone; null when too little was sung. */
export function heldNote(frames) {
  const voiced = frames.filter((m) => Number.isFinite(m)).slice(SETTLE_FRAMES);
  return voiced.length >= MIN_FRAMES ? Math.round(median(voiced)) : null;
}

/** { low, high } of a melody without its outer 5% of notes; null when there are none. */
export function songRange(notes) {
  const pitches = notes.filter((n) => n.duration > 0).map((n) => Math.round(n.pitch)).sort((a, b) => a - b);
  if (!pitches.length) return null;
  const cut = Math.floor(pitches.length * TRIM);
  return { low: pitches[cut], high: pitches[pitches.length - 1 - cut] };
}

/** The shift (semitones, within the key control's limit) that best fits a melody into a voice. */
export function suggestShift(notes, voice) {
  const song = songRange(notes);
  if (!song || !voice) return null;
  let best = null;
  for (let shift = -MAX_SHIFT; shift <= MAX_SHIFT; shift++) {
    for (const octave of [0, -12, 12]) {
      const low = song.low + shift + octave;
      const high = song.high + shift + octave;
      const outside = Math.max(0, voice.low - low) + Math.max(0, high - voice.high);
      const cost = [outside, Math.abs(shift), Math.abs(octave)];
      if (!best || compare(cost, best.cost) < 0) best = { cost, shift, octave };
    }
  }
  return { shift: best.shift, fits: best.cost[0] === 0, octave: best.octave };
}

function compare(a, b) {
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] - b[i];
  return 0;
}

export function loadRange(storage = globalThis.localStorage) {
  try {
    const value = JSON.parse(storage?.getItem(KEY) ?? "null");
    return value && Number.isFinite(value.low) && Number.isFinite(value.high) && value.low < value.high ? value : null;
  } catch {
    return null;
  }
}

export function saveRange(range, storage = globalThis.localStorage) {
  try {
    storage?.setItem(KEY, JSON.stringify({ low: range.low, high: range.high }));
  } catch {
    // storage unavailable: the range lasts for this page
  }
}
