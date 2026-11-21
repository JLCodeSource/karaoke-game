import { test } from "node:test";
import assert from "node:assert/strict";
import { heldNote, loadRange, saveRange, songRange, suggestShift } from "../js/voice-range.js";

function memoryStorage() {
  const data = new Map();
  return { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v), data };
}

const notes = (pitches) => pitches.map((pitch, i) => ({ pitch, start: i, duration: 0.5 }));

test("a held note is the middle of the steady part, ignoring silence and the first wobble", () => {
  const frames = [null, 47.2, 45.1, 45.0, 44.9, 45.2, 45.0, null, 45.1, 44.8];
  assert.equal(heldNote(frames), 45);
  assert.equal(heldNote([null, null, 60]), null, "too little sung to tell");
});

test("the song's range ignores its outer notes", () => {
  const tune = notes([...Array(40).fill(60), ...Array(40).fill(67), 84]);
  assert.deepEqual(songRange(tune), { low: 60, high: 67 });
  assert.equal(songRange([]), null);
});

test("a song that already fits needs no change", () => {
  assert.deepEqual(suggestShift(notes([60, 64, 67]), { low: 55, high: 72 }), { shift: 0, fits: true, octave: 0 });
});

test("a song too high is moved down by the smallest step that fits", () => {
  assert.deepEqual(suggestShift(notes([64, 69, 74]), { low: 55, high: 71 }), { shift: -3, fits: true, octave: 0 });
});

test("singing an octave down counts: a deep voice is not told to drop six semitones", () => {
  // the song sits an octave above this voice: sung an octave down it fits as it is
  assert.deepEqual(suggestShift(notes([60, 64, 67]), { low: 43, high: 57 }), { shift: 0, fits: true, octave: -12 });
});

test("when nothing fits, the closest is suggested and said not to fit", () => {
  const wide = notes([48, 60, 72, 79]); // three octaves of song
  const found = suggestShift(wide, { low: 55, high: 67 });
  assert.equal(found.fits, false);
  assert.ok(Math.abs(found.shift) <= 6);
});

test("the range is remembered; junk is ignored", () => {
  const s = memoryStorage();
  saveRange({ low: 48, high: 67 }, s);
  assert.deepEqual(loadRange(s), { low: 48, high: 67 });
  s.data.set("voiceRange", JSON.stringify({ low: 70, high: 50 }));
  assert.equal(loadRange(s), null, "low above high is not a range");
  assert.equal(loadRange({ getItem() { throw new Error("no"); } }), null);
});
