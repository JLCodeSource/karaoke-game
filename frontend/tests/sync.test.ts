import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeLyrics, groupWordsIntoLines, activeLineIndex, activeWordIndex } from "../js/sync.js";
import { must } from "./helpers.ts";

const words = [
  { text: "a", start: 1, duration: 0.5 }, { text: "b", start: 1.5, duration: 0.5 },
  { text: "c", start: 5, duration: 0.5 }, { text: "d", start: 5.5, duration: 0.5 },
];

test("groups by gap", () => {
  const lines = groupWordsIntoLines(words);
  assert.deepEqual(lines.map((l) => l.text), ["a b", "c d"]);
});
test("groups by max words", () => {
  assert.equal(groupWordsIntoLines(words, { maxWords: 1 }).length, 4);
});
test("active line before/during/after", () => {
  const lines = groupWordsIntoLines(words);
  assert.equal(activeLineIndex(lines, 0), -1);
  assert.equal(activeLineIndex(lines, 1.2), 0);
  assert.equal(activeLineIndex(lines, 3), 0);
  assert.equal(activeLineIndex(lines, 5.2), 1);
  assert.equal(activeLineIndex(lines, 99), 1);
  assert.equal(activeLineIndex([], 1), -1);
});
test("active word", () => {
  const [l] = groupWordsIntoLines(words);
  assert.equal(activeWordIndex(l, 0.5), -1);
  assert.equal(activeWordIndex(l, 1.6), 1);
  assert.equal(activeWordIndex(null, 1), -1);
});
test("normalize sorts timed words and drops blanks", () => {
  const r = normalizeLyrics([{ text: "b", start: 2, duration: 1 }, { text: " ", start: 1, duration: 1 }, { text: "a", start: 1, duration: 1 }]);
  assert.equal(r.timed, true);
  assert.deepEqual(r.words.map((w) => w.text), ["a", "b"]);
});
test("untimed lyrics fall back to even spread and are flagged", () => {
  const r = normalizeLyrics(["one", "two", "three", "four"], 8);
  assert.equal(r.timed, false);
  assert.deepEqual(r.words.map((w) => w.start), [0, 2, 4, 6]);
});
test("empty/invalid lyrics", () => {
  assert.deepEqual(normalizeLyrics(undefined).words, []);
});

test("normalizeLyrics unwraps the {lyrics: [...]} document shape", () => {
  const { words, timed } = normalizeLyrics({ extra: "ignored", lyrics: [{ text: "la", start: 2, duration: 1 }, { text: "da", start: 1, duration: 1 }] });
  assert.equal(timed, true);
  assert.deepEqual(words.map((w) => w.text), ["da", "la"]);
});
test("normalizeLyrics treats anything else as no lyrics", () => {
  assert.deepEqual(normalizeLyrics({ lyrics: "nope" }).words, []);
  assert.deepEqual(normalizeLyrics(null).words, []);
});

test("lyrics given as whole timed lines stay one sung line each, with their words spread over the line", () => {
  const items = [
    { text: "paper lanterns drifting", start: 2, duration: 3 },
    { text: "over quiet water", start: 5.2, duration: 3 },
    { text: "home", start: 8.4, duration: 1 },
  ];
  const lines = groupWordsIntoLines(items);
  assert.deepEqual(lines.map((l) => l.text), ["paper lanterns drifting", "over quiet water", "home"]);
  const first = must(lines[0]);
  assert.deepEqual(first.words.map((w) => w.text), ["paper", "lanterns", "drifting"]);
  assert.deepEqual(first.words.map((w) => w.start), [2, 3, 4]);
  assert.deepEqual([first.start, first.end], [2, 5]);
  assert.equal(activeWordIndex(lines[0], 3.5), 1, "the second word is being sung");
});

test("single-word items are still grouped into lines as before", () => {
  const words = ["a", "b", "c"].map((text, i) => ({ text, start: i * 0.5, duration: 0.4 }));
  assert.deepEqual(groupWordsIntoLines(words).map((l) => l.text), ["a b c"]);
});
