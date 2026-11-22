import { test } from "node:test";
import assert from "node:assert/strict";
import { detectOnsets, estimateLatency, loadLatency, saveLatency } from "../js/calibration.js";
import { brokenStorage, memoryStorage, must } from "./helpers.ts";

/** Frames every 10 ms; `bursts` are [start, end] seconds of loud sound. */
function frames(bursts: [number, number][], until = 6): { t: number; rms: number }[] {
  const out: { t: number; rms: number }[] = [];
  for (let t = 0; t < until; t += 0.01) {
    const loud = bursts.some(([a, b]: [number, number]) => t >= a && t < b);
    out.push({ t: Number(t.toFixed(2)), rms: loud ? 0.3 : 0.004 });
  }
  return out;
}

test("detectOnsets finds the start of each burst", () => {
  const onsets = detectOnsets(frames([[1, 1.2], [2, 2.2], [3.5, 3.7]]));
  assert.equal(onsets.length, 3);
  assert.deepEqual(onsets.map((o) => Math.round(o * 10) / 10), [1, 2, 3.5]);
});

test("detectOnsets ignores a steady level and quiet noise", () => {
  assert.deepEqual(detectOnsets(frames([])), []);
  assert.equal(detectOnsets(frames([[0, 6]])).length <= 1, true);
});

test("detectOnsets does not retrigger inside the refractory period", () => {
  assert.equal(detectOnsets(frames([[1, 1.05], [1.1, 1.15]])).length, 1);
});

test("estimateLatency is the median offset", () => {
  const clicks = [1, 2, 3, 4];
  assert.ok(Math.abs(must(estimateLatency(clicks, [1.2, 2.18, 3.25, 4.2])) - 0.2) < 1e-9);
});

test("estimateLatency allows slightly early taps and ignores unrelated onsets", () => {
  const got = estimateLatency([1, 2, 3, 4], [0.97, 2.02, 2.9, 3.05, 4.04]);
  assert.ok(Math.abs(must(got)) < 0.03); // offsets -0.03, 0.02, -0.1 (the 2.9 onset is just inside the window) and 0.04
});

test("estimateLatency needs enough matches", () => {
  assert.equal(estimateLatency([1, 2, 3, 4], [1.1, 2.1]), null);
  assert.equal(estimateLatency([1, 2, 3, 4], []), null);
});

test("latency persists through storage and survives a broken one", () => {
  const storage = memoryStorage();
  assert.equal(loadLatency(storage), 0);
  saveLatency(0.18, storage);
  assert.equal(loadLatency(storage), 0.18);
  const broken = brokenStorage;
  assert.equal(loadLatency(broken), 0);
  assert.doesNotThrow(() => saveLatency(0.1, broken));
});
