import { test } from "node:test";
import assert from "node:assert/strict";
import { createScorer, type Scorer } from "../js/score.js";
import { must } from "./helpers.ts";
import { breakdown, createLineJudge, linesOfNotes, ratingFor } from "../js/line-score.js";

const lines = [
  { start: 0, end: 2, text: "paper lanterns drifting" },
  { start: 4, end: 6, text: "over quiet water" },
  { start: 10, end: 11, text: "(instrumental cue)" },
];
const notes = [
  { pitch: 60, start: 0, duration: 1 },
  { pitch: 62, start: 1, duration: 1 },
  { pitch: 64, start: 3.9, duration: 1 }, // starts just before its words
  { pitch: 65, start: 5, duration: 2 }, // held past the last word
];

function sing(scorer: Scorer, t0: number, t1: number, midiAt: (t: number) => number | null): void {
  for (let t = t0; t < t1 - 1e-9; t += 0.02) scorer.addSample(Number(t.toFixed(3)), midiAt(t));
}

test("ratings follow the note grade thresholds", () => {
  assert.equal(ratingFor(90), "Perfect");
  assert.equal(ratingFor(70), "Great");
  assert.equal(ratingFor(40), "OK");
  assert.equal(ratingFor(10), "Missed");
});

test("each note belongs to the line it is sung in, including a slightly early start", () => {
  assert.deepEqual(linesOfNotes(notes, lines), [[0, 1], [2, 3], []]);
});

test("a line is judged once, when its last note has ended, with a duration-weighted percentage", () => {
  const scorer = createScorer(notes);
  const judge = createLineJudge(lines, notes, scorer);
  sing(scorer, 0, 1, () => 60); // first note right
  sing(scorer, 1, 2, () => 70); // second note wrong
  assert.deepEqual(judge.update(1.5), [], "not finished yet");
  const done = must(judge.update(2.2)[0]);
  assert.equal(done.index, 0);
  assert.ok(Math.abs(done.percent - 50) <= 1, `about half: ${done.percent}`); // the first sample covers no time
  assert.equal(done.rating, "OK");
  assert.deepEqual(judge.update(2.5), [], "not judged twice");
});

test("a line ends with its last note, not its last word", () => {
  const scorer = createScorer(notes);
  const judge = createLineJudge(lines, notes, scorer);
  assert.deepEqual(judge.update(6.5).map((l) => l.index), [0]);
  assert.deepEqual(judge.update(7.2).map((l) => l.index), [1]);
});

test("lines without notes are never judged", () => {
  const scorer = createScorer(notes);
  const judge = createLineJudge(lines, notes, scorer);
  assert.deepEqual(judge.update(20).map((l) => l.index), [0, 1]);
});

test("the scorer's latency delays judging", () => {
  const scorer = createScorer(notes, { latency: 0.3 });
  const judge = createLineJudge(lines, notes, scorer);
  assert.deepEqual(judge.update(2.2), []);
  assert.equal(judge.update(2.4).length, 1);
});

test("seeking back lets the lines after it be judged again", () => {
  const scorer = createScorer(notes);
  const judge = createLineJudge(lines, notes, scorer);
  judge.update(8);
  judge.update(3);
  assert.deepEqual(judge.update(8).map((l) => l.index), [1]);
  judge.reset();
  assert.deepEqual(judge.update(8).map((l) => l.index), [0, 1]);
});

test("the breakdown lists scored lines and picks out the weakest", () => {
  const scorer = createScorer(notes);
  sing(scorer, 0, 2, () => 60.2); // line 0: first note right, second wrong (62 vs 60.2 is 1.8 off)
  sing(scorer, 3.9, 7, (t: number) => (t < 4.9 ? 64 : 65)); // line 1: all right
  const rows = breakdown(lines, notes, scorer, { weakest: 1 });
  assert.deepEqual(rows.map((r) => [r.index, r.weak]), [[0, true], [1, false]]);
  assert.ok(Math.abs(must(rows[0]).percent - 50) <= 1);
  assert.ok(must(rows[1]).percent >= 99);
  assert.equal(rows[0]?.text, "paper lanterns drifting");
});

test("perfect lines are never marked weak", () => {
  const scorer = createScorer(notes);
  sing(scorer, 0, 7, (t: number) => notes.find((n) => n.start <= t && t < n.start + n.duration)?.pitch ?? null);
  assert.ok(breakdown(lines, notes, scorer).every((r) => !r.weak));
});
