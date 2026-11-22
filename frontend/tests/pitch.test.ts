import { test } from "node:test";
import assert from "node:assert/strict";
import { detectPitch, createSmoother, rms } from "../js/pitch.js";
import { must } from "./helpers.ts";

const RATE = 48000;
function tone(hz: number, { size = 2048, harmonics = 1, amp = 0.5 }: { size?: number; harmonics?: number; amp?: number } = {}): Float32Array {
  const out = new Float32Array(size);
  for (let i = 0; i < size; i++) {
    for (let h = 1; h <= harmonics; h++) out[i] = (out[i] ?? 0) + (amp / h) * Math.sin((2 * Math.PI * hz * h * i) / RATE);
  }
  return out;
}

test("detects pure tones across the vocal range within a few cents", () => {
  for (const hz of [82.41, 130.81, 220, 440, 659.25]) {
    const got = detectPitch(tone(hz), RATE);
    assert.ok(got, `no pitch for ${hz}`);
    const cents = 1200 * Math.log2(got.hz / hz);
    assert.ok(Math.abs(cents) < 5, `${hz} Hz off by ${cents.toFixed(1)} cents`);
  }
});

test("detects the fundamental of a harmonic-rich voice-like tone, not an overtone", () => {
  const got = detectPitch(tone(196, { harmonics: 6 }), RATE);
  assert.ok(Math.abs(must(got).hz - 196) < 1.5);
  assert.ok(must(got).clarity > 0.8);
});

test("returns the MIDI number", () => {
  assert.ok(Math.abs(must(detectPitch(tone(440), RATE)).midi - 69) < 0.05);
});

test("silence and quiet noise give no pitch", () => {
  assert.equal(detectPitch(new Float32Array(2048), RATE), null);
  let seed = 1;
  const noise = Float32Array.from({ length: 2048 }, () => ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5) * 0.002);
  assert.equal(detectPitch(noise, RATE), null);
});

test("loud noise has no clear period", () => {
  let seed = 7;
  const noise = Float32Array.from({ length: 2048 }, () => ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5) * 0.8);
  assert.equal(detectPitch(noise, RATE), null);
});

test("rms of a sine is amp/sqrt(2)", () => {
  assert.ok(Math.abs(rms(tone(440, { amp: 1 })) - Math.SQRT1_2) < 0.01);
});

test("smoother takes the median and forgets on silence", () => {
  const smooth = createSmoother(3);
  assert.equal(smooth(60), 60);
  assert.equal(smooth(72), 72); // two values: upper median
  assert.equal(smooth(60.2), 60.2);
  assert.equal(smooth(null), null);
  assert.equal(smooth(65), 65);
});
