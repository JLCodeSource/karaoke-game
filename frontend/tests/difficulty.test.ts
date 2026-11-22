import { test } from "node:test";
import assert from "node:assert/strict";
import { describeDifficulty, stars } from "../js/difficulty.js";

test("stars", () => {
  assert.equal(stars({ stars: 3 }), "★★★☆☆");
  assert.equal(stars({ stars: 9 }), "★★★★★");
  assert.equal(stars(null), "");
  assert.equal(stars({}), "");
});

test("the facts behind them", () => {
  assert.equal(
    describeDifficulty({ stars: 2, lowest: "C4", highest: "G5", range_semitones: 19, notes_per_second: 2.5, longest_note: 3.1 }),
    "Difficulty 2 of 5: C4 to G5 (19 semitones), 2.5 notes a second, longest note 3.1 s",
  );
  assert.equal(describeDifficulty({ stars: 1 }), "Difficulty 1 of 5");
  assert.equal(describeDifficulty(null), "");
});
