import { test } from "node:test";
import assert from "node:assert/strict";
import { DEFAULTS } from "../js/score.js";
import { judgeNote, type JudgementOptions } from "../js/judgement.js";

const normal: JudgementOptions = { tolerance: DEFAULTS.tolerance, grades: DEFAULTS.grades };
const judge = (coverage: number, meanError: number | null, options: JudgementOptions = normal) => judgeNote({ coverage, meanError }, options);

test("a held, dead-on note is perfect", () => {
  assert.equal(judge(1, 0), "perfect");
});

test("perfect needs a mean error of at most a quarter of the tolerance and the perfect coverage", () => {
  assert.equal(judge(0.85, 0.25), "perfect");
  assert.equal(judge(0.85, 0.2501), "great");
  assert.equal(judge(0.8499, 0.25), "great");
});

test("great needs half the tolerance and the good coverage", () => {
  assert.equal(judge(0.6, 0.5), "great");
  assert.equal(judge(0.6, 0.5001), "good");
  assert.equal(judge(0.5999, 0.5), "good");
});

test("good needs the whole tolerance and the ok coverage", () => {
  assert.equal(judge(0.35, 1), "good");
  assert.equal(judge(0.35, 1.0001), "miss");
  assert.equal(judge(0.3499, 1), "miss");
});

test("a note that was never voiced is a miss, however much of it there was", () => {
  assert.equal(judge(1, null), "miss");
  assert.equal(judge(0, null), "miss");
});

test("a wider tolerance widens every pitch window", () => {
  const wide = { ...normal, tolerance: 2 };
  assert.equal(judge(0.85, 0.5, wide), "perfect");
  assert.equal(judge(0.85, 0.5), "great");
  assert.equal(judge(0.85, 1.5, wide), "good");
  assert.equal(judge(0.85, 1.5), "miss");
});

test("a narrower tolerance narrows them", () => {
  const strict = { ...normal, tolerance: 0.5 };
  assert.equal(judge(0.85, 0.125, strict), "perfect");
  assert.equal(judge(0.85, 0.2, strict), "great");
  assert.equal(judge(0.85, 0.6, strict), "miss");
});

test("easier grade thresholds lower the coverage each judgement asks for", () => {
  const easy = { ...normal, grades: { perfect: 0.7, good: 0.4, ok: 0.2 } };
  assert.equal(judge(0.7, 0.1, easy), "perfect");
  assert.equal(judge(0.7, 0.1), "great");
  assert.equal(judge(0.2, 0.9, easy), "good");
  assert.equal(judge(0.2, 0.9), "miss");
});
