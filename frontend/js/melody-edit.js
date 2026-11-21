// Checking and correcting a song's melody notes (pure). The vocal track's own pitch, frame by frame, is the reference;
// notes it disagrees with are suspects. Edits (delete, move by semitones) can be undone one at a time.

import { detectPitch } from "./pitch.js";

const PICK_SEMITONES = 1.5; // how far from a note's pitch a click may land and still pick it
const SUSPECT_SEMITONES = 2; // the vocal this far from a note (octaves forgiven)...
const SUSPECT_SHARE = 0.6; // ...for this share of the note's voiced frames makes it a suspect

// A separated vocal is breathier and more reverberant than a close microphone: the microphone's clarity threshold
// (0.15) found a pitch in 1 frame in 10 of a sung passage; 0.3 finds 4 in 10 there.
export const STEM_DETECT = { threshold: 0.3, minRms: 0.005 };

const copy = (notes) => notes.map((n) => ({ ...n }));

export function createEditor(initial) {
  const original = copy(initial);
  let notes = copy(initial);
  let selected = -1;
  const history = [];
  const change = (next) => {
    history.push(notes);
    notes = next;
  };
  return {
    notes: () => copy(notes),
    selected: () => selected,
    changes: () => history.length,
    select(index) {
      selected = index >= 0 && index < notes.length ? index : -1;
    },
    /** Index of the note sounding at time t closest to pitch `midi`, or -1. */
    noteAt(t, midi) {
      let best = -1;
      let bestOff = PICK_SEMITONES;
      notes.forEach((n, i) => {
        const off = Math.abs(n.pitch - midi);
        if (t >= n.start && t <= n.start + n.duration && off <= bestOff) {
          best = i;
          bestOff = off;
        }
      });
      return best;
    },
    remove() {
      if (selected < 0) return;
      change(notes.filter((_, i) => i !== selected));
      selected = -1;
    },
    move(semitones) {
      if (selected < 0) return;
      const next = copy(notes);
      next[selected].pitch = Math.min(127, Math.max(0, next[selected].pitch + semitones));
      change(next);
    },
    undo() {
      if (!history.length) return;
      notes = history.pop();
      if (selected >= notes.length) selected = -1;
    },
    /** True when the notes differ from where editing started. */
    edited: () => JSON.stringify(notes) !== JSON.stringify(original),
  };
}

/** The pitch of mono samples (a vocal stem) every `hop` samples: [{ t (frame centre, s), midi or null }]. */
export function analysePitch(samples, sampleRate, { frame = 2048, hop = 1024, detect = STEM_DETECT } = {}) {
  const out = [];
  for (let start = 0; start + frame <= samples.length; start += hop) {
    const found = detectPitch(samples.subarray(start, start + frame), sampleRate, detect);
    out.push({ t: (start + frame / 2) / sampleRate, midi: found ? found.midi : null });
  }
  return out;
}

/** Indices of notes the vocal mostly disagrees with (by more than 2 semitones, octaves forgiven). */
export function suspectNotes(notes, curve) {
  const suspects = [];
  notes.forEach((n, i) => {
    const inside = curve.filter((p) => p.midi !== null && p.t >= n.start && p.t <= n.start + n.duration);
    if (inside.length < 3) return;
    const off = inside.filter((p) => {
      const d = p.midi - n.pitch;
      return Math.abs(d - 12 * Math.round(d / 12)) > SUSPECT_SEMITONES;
    });
    if (off.length / inside.length >= SUSPECT_SHARE) suspects.push(i);
  });
  return suspects;
}
