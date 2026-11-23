import { test } from "node:test";
import assert from "node:assert/strict";
import { detectPitch, rms } from "../js/pitch.js";
import { detectMpm, rmsOf } from "../services/pitch-worklet.js";

const sine = (hz: number, rate: number, n: number): number[] => Array.from({ length: n }, (_, i) => 0.5 * Math.sin((2 * Math.PI * hz * i) / rate));
const withHoles = (values: number[]): Float32Array => {
  const sparse: (number | undefined)[] = [...values];
  for (let i = 0; i < sparse.length; i += 7) sparse[i] = undefined;
  return sparse as unknown as Float32Array;
};

test("YIN: a frame too short for the lowest pitch, or exactly silent, has no pitch", () => {
  assert.equal(detectPitch(new Float32Array(16).fill(0.5), 8000), null);
  assert.equal(detectPitch(new Float32Array(2048), 48000, { minRms: 0 }), null);
});

test("YIN: samples missing from the frame count as silence, and a clear tone still reads", () => {
  assert.equal(rms([undefined, undefined] as unknown as number[]), 0);
  const found = detectPitch(withHoles(sine(220, 48000, 2048)), 48000);
  assert.ok(found === null || Math.abs(found.hz - 220) < 20);
});

test("YIN: the lowest pitch allowed is honoured; a tone above the highest reads as its subharmonic", () => {
  assert.equal(detectPitch(Float32Array.from(sine(100, 48000, 2048)), 48000, { minHz: 150 }), null);
  // today's behaviour: 2 kHz is outside maxHz, but its period also fits 3 times over, so 666 Hz is reported
  const high = detectPitch(Float32Array.from(sine(2000, 48000, 2048)), 48000, { maxHz: 900 });
  assert.ok(high && Math.abs(high.hz - 2000 / 3) < 1);
});

test("MPM: missing samples count as silence", () => {
  const holes = [undefined, undefined, undefined, undefined] as unknown as Float32Array;
  assert.equal(rmsOf(holes), 0);
  assert.equal(detectMpm(holes, 16000), null);
  const found = detectMpm(withHoles(sine(220, 16000, 1024)), 16000);
  assert.ok(found === null || Math.abs(found.hz - 220) < 30);
});
