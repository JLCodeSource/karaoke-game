import { test } from "node:test";
import assert from "node:assert/strict";
import { must } from "./helpers.ts";
import { cueAt } from "../js/countdown.js";

const lines = [
  { start: 6, end: 9, text: "paper lanterns drifting" },
  { start: 9.5, end: 12, text: "over quiet water" },
  { start: 30, end: 33, text: "until the morning" },
];

test("nothing to show while singing or in short gaps", () => {
  assert.equal(cueAt(lines, 7), null);
  assert.equal(cueAt(lines, 9.2), null, "half a second between lines is not a break");
  assert.equal(cueAt([], 1), null);
  assert.equal(cueAt(lines, 40), null, "after the last line");
});

test("a long wait before the first line shows how long, then counts 3, 2, 1", () => {
  assert.deepEqual(cueAt(lines, 0.5), { next: 0, text: "paper lanterns drifting", seconds: 6, count: null });
  assert.deepEqual(cueAt(lines, 3.2), { next: 0, text: "paper lanterns drifting", seconds: 3, count: 3 });
  assert.equal(cueAt(lines, 4.5)?.count, 2);
  assert.equal(cueAt(lines, 5.5)?.count, 1);
  assert.equal(cueAt(lines, 6), null, "the line has started");
});

test("an instrumental break after a line gets the same treatment", () => {
  assert.equal(cueAt(lines, 12.5), null, "just after a line ends, nothing yet");
  const waiting = cueAt(lines, 15);
  assert.deepEqual([waiting?.next, waiting?.seconds, waiting?.count], [2, 15, null]);
  assert.equal(cueAt(lines, 27.5)?.count, 3);
});

test("a short intro gets only the count it has room for", () => {
  const quick = [{ start: 2, end: 4, text: "straight in" }];
  assert.equal(cueAt(quick, 0.2)?.count, 2);
  assert.equal(cueAt(quick, 1.5)?.count, 1);
});

test("a long next line is quoted only in part", () => {
  const long = [{ start: 10, end: 20, text: "one two three four five six seven eight nine ten eleven twelve thirteen fourteen" }];
  const text = must(cueAt(long, 1)).text;
  assert.ok(text.length <= 61);
  assert.ok(text.endsWith("\u2026"));
  assert.ok(text.startsWith("one two three"));
});

test("a positive lyric offset starts the song before lyric time 0: the intro is still counted", () => {
  assert.deepEqual(cueAt(lines, -1), { next: 0, text: "paper lanterns drifting", seconds: 7, count: null });
});
