import { test } from "node:test";
import assert from "node:assert/strict";
import { MAX_POINTS, createRecorder, ghostRuns, loadGhost, saveIfBest } from "../js/ghost.js";

function memoryStorage() {
  const data = new Map();
  return { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v), data };
}

test("a recording keeps time and pitch, rounded small, and marks silences", () => {
  const rec = createRecorder();
  rec.add(1.0034, 60.04);
  rec.add(1.05, null);
  rec.add(1.1, 61.97);
  assert.deepEqual(rec.points(), [[1, 60], [1.05, null], [1.1, 62]]);
  rec.reset();
  assert.deepEqual(rec.points(), []);
});

test("a recording has a limit", () => {
  const rec = createRecorder();
  for (let i = 0; i < MAX_POINTS + 10; i++) rec.add(i * 0.02, 60);
  assert.equal(rec.points().length, MAX_POINTS);
});

test("only a better score replaces the stored best", () => {
  const s = memoryStorage();
  assert.deepEqual(saveIfBest("song", [[1, 60]], 70, s), { saved: true, best: 70 });
  assert.deepEqual(saveIfBest("song", [[1, 50]], 65, s), { saved: false, best: 70 });
  assert.deepEqual(loadGhost("song", s), { score: 70, points: [[1, 60]] });
  assert.deepEqual(saveIfBest("song", [[1, 62]], 80, s), { saved: true, best: 80 });
  assert.deepEqual(loadGhost("song", s).points, [[1, 62]]);
  assert.equal(loadGhost("other", s), null);
});

test("empty attempts are not kept; junk and broken storage are tolerated", () => {
  const s = memoryStorage();
  assert.deepEqual(saveIfBest("song", [], 90, s), { saved: false, best: null });
  s.data.set("ghost:song", "nope");
  assert.equal(loadGhost("song", s), null);
  assert.equal(loadGhost("song", { getItem() { throw new Error("no"); } }), null);
  assert.deepEqual(saveIfBest("song", [[1, 60]], 50, { getItem: () => null, setItem() { throw new Error("full"); } }), { saved: false, best: null });
});

test("runs for a window break on silence and gaps", () => {
  const points = [[1, 60], [1.05, 60.5], [1.1, null], [1.15, 62], [2, 64], [2.05, 64]];
  const runs = ghostRuns(points, 0, 5);
  assert.deepEqual(runs.map((r) => r.points.map((p) => p.t)), [[1, 1.05], [1.15], [2, 2.05]]);
  assert.ok(runs.every((r) => r.status === "ghost"));
  assert.deepEqual(ghostRuns(points, 1.9, 3).map((r) => r.points.length), [2]);
});
