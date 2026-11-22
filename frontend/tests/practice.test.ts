import { test } from "node:test";
import assert from "node:assert/strict";
import { createScorer, type Scorer } from "../js/score.js";
import { must } from "./helpers.ts";
import { LEAD_IN, SPEEDS, TAIL, createPractice, describeLoop, loopFor, playFrom } from "../js/practice.js";

const lines = [
  { start: 0, end: 2, text: "paper lanterns drifting" },
  { start: 4, end: 6, text: "over quiet water" },
  { start: 8, end: 9, text: "until the morning" },
];
const notes = [
  { pitch: 60, start: 0, duration: 1 },
  { pitch: 62, start: 1, duration: 1 },
  { pitch: 64, start: 4, duration: 1 },
  { pitch: 65, start: 5, duration: 2 }, // held past the line's last word
  { pitch: 67, start: 8, duration: 1 },
];

function sing(scorer: Scorer, t0: number, t1: number, midiAt: (t: number) => number | null): void {
  for (let t = t0; t < t1 - 1e-9; t += 0.02) scorer.addSample(Number(t.toFixed(3)), midiAt(t));
}

test("speeds run from full speed down to half", () => {
  assert.equal(SPEEDS[0], 1);
  assert.equal(SPEEDS.at(-1), 0.5);
});

test("a loop covers its lines' words and notes, whichever ends later", () => {
  const one = loopFor(lines, notes, 1);
  assert.deepEqual([one.first, one.last, one.start, one.end], [1, 1, 4, 7]);
  assert.deepEqual(one.notes, [2, 3]);
  const two = loopFor(lines, notes, 2, 0); // given backwards
  assert.deepEqual([two.first, two.last, two.start, two.end], [0, 2, 0, 9]);
  assert.deepEqual(two.notes, [0, 1, 2, 3, 4]);
});

test("playback starts a lead-in before the loop, never before the song", () => {
  assert.equal(playFrom(loopFor(lines, notes, 1)), 4 - LEAD_IN);
  assert.equal(playFrom(loopFor(lines, notes, 0)), 0);
});

test("describing a loop", () => {
  assert.equal(describeLoop(loopFor(lines, notes, 1)), "line 2");
  assert.equal(describeLoop(loopFor(lines, notes, 0, 2)), "lines 1-3");
});

test("each pass is scored on its own, then the loop goes back to the lead-in", () => {
  const scorer = createScorer(notes);
  const practice = createPractice(scorer, notes, lines);
  practice.set(loopFor(lines, notes, 1));
  sing(scorer, 4, 7, () => 70); // a bad pass
  assert.equal(practice.tick(6.9), null, "still inside the loop");
  const first = must(practice.tick(7 + TAIL));
  assert.equal(first.seekTo, 2);
  assert.deepEqual([first.pass, first.percent, first.best], [1, 0, 0]);
  sing(scorer, 4, 7, (t: number) => (t < 5 ? 64 : 65)); // a good pass
  const second = must(practice.tick(7 + TAIL));
  assert.equal(second.pass, 2);
  assert.ok(second.percent >= 98, `the good pass is not dragged down by the bad one: ${second.percent}`);
  assert.equal(second.best, second.percent);
  assert.deepEqual(practice.passes(), [0, second.percent]);
});

test("the singer's latency delays the wrap", () => {
  const scorer = createScorer(notes, { latency: 0.25 });
  const practice = createPractice(scorer, notes, lines);
  practice.set(loopFor(lines, notes, 1));
  assert.equal(practice.tick(7 + TAIL), null);
  assert.ok(practice.tick(7 + TAIL + 0.25));
});

test("extending reaches to another line; clearing stops looping", () => {
  const scorer = createScorer(notes);
  const practice = createPractice(scorer, notes, lines);
  assert.equal(practice.tick(100), null, "no loop, no wrap");
  practice.set(loopFor(lines, notes, 1));
  practice.extend(2);
  assert.deepEqual([practice.loop()?.first, practice.loop()?.last], [1, 2]);
  practice.extend(0);
  assert.deepEqual([practice.loop()?.first, practice.loop()?.last], [0, 2]);
  practice.clear();
  assert.equal(practice.loop(), null);
  assert.equal(practice.tick(100), null);
});

test("setting a loop forgets what was sung there before", () => {
  const scorer = createScorer(notes);
  sing(scorer, 4, 7, (t: number) => (t < 5 ? 64 : 65));
  const practice = createPractice(scorer, notes, lines);
  practice.set(loopFor(lines, notes, 1));
  assert.equal(scorer.noteResult(2).coverage, 0);
  assert.ok(scorer.noteResult(0).coverage === 0, "other lines untouched (never sung)");
});

test("forget clears only the notes asked for", () => {
  const scorer = createScorer(notes);
  sing(scorer, 0, 7, (t: number) => notes.find((n) => n.start <= t && t < n.start + n.duration)?.pitch ?? null);
  scorer.forget([2, 3]);
  assert.equal(scorer.noteResult(2).coverage, 0);
  assert.ok(scorer.noteResult(0).coverage > 0.9);
});
