// Each singer is scored on their own.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createSingerTrack, type SingerTrack } from "../js/singer-track.js";

const notes = [{ pitch: 60, start: 1, duration: 1 }, { pitch: 64, start: 3, duration: 1 }];
/** Sing `midi` from `from` to `to`, a report every 50 ms. */
function sing(track: SingerTrack, midi: number, from: number, to: number): void {
  for (let t = from; t <= to; t += 0.05) track.sample(t, midi);
}

test("two singers on the same notes keep their own scores and pitch lines", () => {
  const ann = createSingerTrack(notes, "Ann", 0);
  const bo = createSingerTrack(notes, "Bo", 0);
  sing(ann, 60, 1, 2);
  sing(ann, 64, 3, 4);
  sing(bo, 67, 1, 2);
  assert.equal(ann.name, "Ann");
  assert.ok(ann.result().summary.score > 90);
  assert.ok(bo.result().summary.score < 10);
  assert.equal(ann.result().judgements.miss, 0);
  assert.equal(ann.result().combo.best, 2);
  assert.equal(bo.midi(), 67);
  assert.ok(bo.trail.samples().length > 0);
});

test("a track knows whether anything was voiced, and its latency shifts the samples back", () => {
  const late = createSingerTrack(notes, "Late", 0.5);
  assert.equal(late.voiced(), false);
  assert.equal(late.midi(), null);
  sing(late, 60, 1.5, 2.5);
  assert.equal(late.voiced(), true);
  assert.ok(late.result().summary.score > 45, "heard half a second late, counted on its note");
});
