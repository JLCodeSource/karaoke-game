import { test } from "node:test";
import assert from "node:assert/strict";
import type { Judgement } from "../js/judgement.js";
import { COMBO_PER_TIER, COMBO_SHOW_AT, MAX_MULTIPLIER, NOTE_POINTS, advanceCombo, comboMultiplier, comboOf, emptyCombo, formatCombo, formatComboResult } from "../js/combo.js";

const run = (j: Judgement, n: number): Judgement[] => Array.from({ length: n }, () => j);

test("the tuning is named and sane", () => {
  assert.equal(COMBO_PER_TIER, 4);
  assert.equal(MAX_MULTIPLIER, 4);
  assert.deepEqual(NOTE_POINTS, { perfect: 100, great: 80, good: 50, miss: 0 });
});

test("the multiplier steps up every COMBO_PER_TIER notes, on the boundary", () => {
  const at = (combo: number): number => comboMultiplier(combo);
  assert.deepEqual([0, 3].map(at), [1, 1]);
  assert.deepEqual([4, 7].map(at), [2, 2]);
  assert.deepEqual([8, 11].map(at), [3, 3]);
  assert.equal(at(12), 4);
});

test("the multiplier stops at the cap", () => {
  assert.equal(comboMultiplier(12), MAX_MULTIPLIER);
  assert.equal(comboMultiplier(13), MAX_MULTIPLIER);
  assert.equal(comboMultiplier(10_000), MAX_MULTIPLIER);
});

test("a fresh run has no combo and no points", () => {
  assert.deepEqual(emptyCombo(), { combo: 0, best: 0, score: 0 });
  assert.deepEqual(comboOf([]), emptyCombo());
});

test("Perfect and Great each add one to the combo and score their points", () => {
  assert.deepEqual(advanceCombo(emptyCombo(), "perfect"), { combo: 1, best: 1, score: 100 });
  assert.deepEqual(advanceCombo(emptyCombo(), "great"), { combo: 1, best: 1, score: 80 });
});

test("Good holds the combo: it neither grows nor breaks, and scores its points", () => {
  const held = advanceCombo({ combo: 5, best: 7, score: 10 }, "good");
  assert.deepEqual(held, { combo: 5, best: 7, score: 10 + NOTE_POINTS.good * 2 });
});

test("Miss breaks the combo to zero, keeps the best, and scores nothing", () => {
  assert.deepEqual(advanceCombo({ combo: 9, best: 9, score: 500 }, "miss"), { combo: 0, best: 9, score: 500 });
});

test("a note scores with the multiplier the combo had before it", () => {
  const four = comboOf(run("perfect", 4));
  assert.deepEqual(four, { combo: 4, best: 4, score: 400 });
  assert.equal(advanceCombo(four, "perfect").score, 400 + 100 * 2);
});

test("a long clean run adds up across every tier and the cap", () => {
  // 4 x 1, 4 x 2, 4 x 3, then 4 x 4 at the cap, 100 each
  assert.deepEqual(comboOf(run("perfect", 16)), { combo: 16, best: 16, score: 4000 });
  assert.equal(comboOf(run("perfect", 20)).score, 4000 + 4 * 400);
});

test("after a break the best stays and the climb starts again at one", () => {
  const state = comboOf([...run("perfect", 5), "miss", ...run("great", 2)]);
  assert.equal(state.best, 5);
  assert.equal(state.combo, 2);
  assert.equal(state.score, 400 + 100 * 2 + 0 + 80 + 80);
});

test("a run that never reaches its old best leaves the best alone", () => {
  assert.equal(comboOf([...run("perfect", 6), "miss", ...run("perfect", 3)]).best, 6);
});

test("the combo is shown from a small threshold", () => {
  assert.equal(COMBO_SHOW_AT, 3);
});

test("the combo reads as a count, with the multiplier once it is above one", () => {
  assert.equal(formatCombo(3), "3 in a row");
  assert.equal(formatCombo(COMBO_PER_TIER - 1), "3 in a row");
  assert.equal(formatCombo(COMBO_PER_TIER), "4 in a row · x2");
  assert.equal(formatCombo(9), "9 in a row · x3");
  assert.equal(formatCombo(30), "30 in a row · x4");
});

test("the result line gives the best combo and the combo score", () => {
  assert.equal(formatComboResult({ best: 12, score: 3400 }), "Best combo 12 · Combo score 3400");
  assert.equal(formatComboResult({ best: 0, score: 0 }), "Best combo 0 · Combo score 0");
});
