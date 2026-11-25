import { test } from "node:test";
import assert from "node:assert/strict";
import { must } from "./helpers.ts";
import { Decimator, PitchTracker, type PitchReport, RingWindow, SETTINGS, detectMpm, rmsOf } from "../services/pitch-worklet.js";

const cents = (hz: number, ref: number): number => 1200 * Math.log2(hz / ref);

function tone(hz: number, rate: number, seconds: number, { amp = 0.5, harmonics = 1, noise = 0, seed = 1 }: { amp?: number; harmonics?: number; noise?: number; seed?: number } = {}): Float32Array {
  const out = new Float32Array(Math.round(rate * seconds));
  let s = seed;
  for (let i = 0; i < out.length; i++) {
    let v = 0;
    for (let k = 1; k <= harmonics; k++) v += Math.sin((2 * Math.PI * hz * k * i) / rate) / k;
    s = (s * 1103515245 + 12345) & 0x7fffffff; // repeatable noise
    out[i] = amp * v + noise * ((s / 0x7fffffff) * 2 - 1);
  }
  return out;
}

function inBlocks(tracker: PitchTracker, signal: Float32Array, size = 128): PitchReport[] {
  const reports: PitchReport[] = [];
  for (let i = 0; i < signal.length; i += size) reports.push(...tracker.push(signal.subarray(i, i + size)));
  return reports;
}

test("MPM finds steady tones across the singing range within a few cents", () => {
  for (const hz of [82.4, 110, 196, 261.6, 440, 659.3, 880]) {
    const found = must(detectMpm(tone(hz, 16000, 0.032), 16000));
    assert.ok(Math.abs(cents(found.hz, hz)) < 5, `${hz} Hz read as ${found.hz}`);
    assert.ok(found.clarity > 0.9);
  }
});

test("MPM picks the fundamental of a harmonic-rich voice, not an octave", () => {
  const found = must(detectMpm(tone(147, 16000, 0.032, { harmonics: 8 }), 16000));
  assert.ok(Math.abs(cents(found.hz, 147)) < 10, `read as ${found.hz}`);
});

test("silence and noise are unvoiced", () => {
  assert.equal(detectMpm(new Float32Array(512), 16000), null);
  assert.equal(detectMpm(tone(220, 16000, 0.032, { amp: 0.001 }), 16000), null); // under the loudness floor
  assert.equal(detectMpm(tone(1, 16000, 0.032, { amp: 0, noise: 0.5 }), 16000), null); // white noise has no clear peak
});

test("out of range and too-short frames give null", () => {
  assert.equal(detectMpm(tone(1500, 16000, 0.032), 16000), null);
  assert.equal(detectMpm(new Float32Array(4).fill(0.5), 16000), null);
});

test("the decimator keeps the voice band and removes what would alias", () => {
  const level = (hz: number): number => {
    const d = new Decimator(3);
    const out = Float32Array.from(d.process(tone(hz, 48000, 0.2, { amp: 1 })));
    return rmsOf(out.subarray(200)) / Math.SQRT1_2; // skip the filter's start-up
  };
  assert.ok(Math.abs(level(1000) - 1) < 0.05, `1 kHz kept at ${level(1000)}`);
  assert.ok(level(12000) < 0.01, `12 kHz should be gone, got ${level(12000)}`);
});

test("decimation does not depend on block size", () => {
  const signal = tone(330, 48000, 0.1, { harmonics: 4 });
  const once = new Decimator(3).process(signal);
  const blocked = new Decimator(3);
  const pieces: number[] = [];
  for (let i = 0; i < signal.length; i += 100) pieces.push(...blocked.process(signal.subarray(i, i + 100)));
  assert.equal(pieces.length, once.length);
  for (let i = 0; i < once.length; i++) assert.ok(Math.abs((pieces[i] ?? 0) - (once[i] ?? 0)) < 1e-6);
});

test("the ring window returns the latest samples in order", () => {
  const ring = new RingWindow(4);
  for (const x of [1, 2, 3]) ring.push(x);
  assert.equal(ring.full, false);
  for (const x of [4, 5, 6]) ring.push(x);
  assert.deepEqual([...ring.copyTo(new Float32Array(4))], [3, 4, 5, 6]);
});

test("the tracker reports a sung note from 48 kHz blocks, about 100 times a second", () => {
  const tracker = new PitchTracker(48000);
  assert.equal(tracker.factor, 3);
  assert.equal(tracker.rate, 16000);
  const reports = inBlocks(tracker, tone(220, 48000, 1, { harmonics: 6 }));
  assert.ok(reports.length > 90 && reports.length <= 100, `${reports.length} reports`);
  const voiced = reports.filter((r) => r.hz !== null);
  assert.ok(voiced.length >= reports.length - 3);
  for (const r of voiced) assert.ok(Math.abs(cents(must(r.hz), 220)) < 10, `read as ${r.hz}`);
});

test("44.1 kHz input works too", () => {
  const tracker = new PitchTracker(44100);
  const voiced = inBlocks(tracker, tone(330, 44100, 0.5)).filter((r) => r.hz !== null);
  assert.ok(voiced.length > 30);
  for (const r of voiced) assert.ok(Math.abs(cents(must(r.hz), 330)) < 10);
});

test("reports say when the window was centred, and the delay is about half a window", () => {
  const tracker = new PitchTracker(48000);
  const reports = inBlocks(tracker, new Float32Array(48000));
  const gaps = reports.slice(1).map((r, i) => r.centreFrame - (reports[i]?.centreFrame ?? 0));
  assert.ok(gaps.every((g) => g === gaps[0]), "evenly spaced");
  assert.ok(Math.abs((gaps[0] ?? 0) - 480) <= 3, `hop ${gaps[0]} input samples`);
  assert.ok(tracker.delaySeconds > SETTINGS.windowSeconds / 2 && tracker.delaySeconds < SETTINGS.windowSeconds);
  assert.ok(reports.every((r) => r.hz === null && r.rms === 0));
});

test("a note that starts mid-stream is reported near where it starts", () => {
  const rate = 48000;
  const signal = new Float32Array(rate);
  signal.set(tone(262, rate, 0.5), rate / 2); // silence, then a note from 0.5 s
  const reports = inBlocks(new PitchTracker(rate), signal);
  const first = reports.find((r) => r.hz !== null);
  assert.ok(first);
  const startsAt = must(first).centreFrame / rate;
  assert.ok(startsAt > 0.48 && startsAt < 0.53, `first voiced window centred at ${startsAt.toFixed(3)} s`);
});
