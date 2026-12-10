import { test } from "node:test";
import assert from "node:assert/strict";
import { JUMP_SECONDS, jumpTarget, notesAfter } from "../js/jump.js";
import { createScorer } from "../js/score.js";

const notes = [1, 4, 7].map((start) => ({ pitch: 60, start, duration: 1 }));

test("a jump moves the clock five seconds, and stops at either end of the song", () => {
  assert.equal(JUMP_SECONDS, 5);
  assert.equal(jumpTarget(12, 5, 100), 17);
  assert.equal(jumpTarget(12, -5, 100), 7);
  assert.equal(jumpTarget(3, -5, 100), 0);
  assert.equal(jumpTarget(98, 5, 100), 100);
  assert.equal(jumpTarget(98, 5, Number.NaN), 103, "the length is not known yet");
});

test("the notes after a point are those not yet over there, one under way included", () => {
  assert.deepEqual(notesAfter(notes, 4.5), [1, 2]);
  assert.deepEqual(notesAfter(notes, 5), [2]);
  assert.deepEqual(notesAfter(notes, 0), [0, 1, 2]);
});

test("a stretch sung again after a jump back is not counted twice", () => {
  const scorer = createScorer(notes);
  const sing = (from: number, to: number): void => {
    for (let t = from; t <= to; t += 0.05) scorer.addSample(t, 60);
  };
  sing(4, 4.4);
  scorer.forget(notesAfter(notes, 4));
  sing(4, 4.4);
  const coverage = scorer.noteResult(1).coverage;
  assert.ok(coverage > 0.3 && coverage < 0.5, `heard once: ${coverage}`);
});
