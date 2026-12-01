import { test } from "node:test";
import assert from "node:assert/strict";
import { DEFAULTS, createScorer, type Scorer } from "../js/score.js";
import { JUDGEMENT_LABELS, JUDGEMENTS, createJudgementTracker, emptyTally, formatTally, judgeNote, judgementsUpTo, tallyJudgements, type JudgementOptions } from "../js/judgement.js";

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

// A four-note melody sung with a different accuracy on each note.
const notes = [
  { pitch: 60, start: 0, duration: 1 },
  { pitch: 62, start: 1, duration: 1 },
  { pitch: 64, start: 2, duration: 1 },
  { pitch: 65, start: 3, duration: 1 },
];

function sing(scorer: Scorer, t0: number, t1: number, midi: number | null): void {
  for (let t = t0; t < t1 - 1e-9; t += 0.02) scorer.addSample(Number(t.toFixed(3)), midi);
}

function sungSong(options = {}): Scorer {
  const scorer = createScorer(notes, options);
  sing(scorer, 0, 1, 60); // dead on: Perfect
  sing(scorer, 1, 2, 62.4); // 0.4 semitones off: Great
  sing(scorer, 2, 3, 64.9); // 0.9 semitones off: Good
  sing(scorer, 3, 4, null); // silent: Miss
  return scorer;
}

test("an empty tally has a zero for every judgement", () => {
  assert.deepEqual(emptyTally(), { perfect: 0, great: 0, good: 0, miss: 0 });
});

test("the tally counts each judgement once", () => {
  assert.deepEqual(tallyJudgements(notes, sungSong()), { perfect: 1, great: 1, good: 1, miss: 1 });
});

test("the tally counts only the notes that have ended by then", () => {
  const scorer = sungSong();
  assert.deepEqual(tallyJudgements(notes, scorer, 0.5), emptyTally());
  assert.deepEqual(tallyJudgements(notes, scorer, 2), { perfect: 1, great: 1, good: 0, miss: 0 });
});

test("the tally follows the scorer's latency", () => {
  const scorer = createScorer(notes, { latency: 0.5 });
  assert.deepEqual(tallyJudgements(notes, scorer, 1.2), emptyTally()); // the singer's clock is at 0.7: the first note is still sounding
  assert.equal(tallyJudgements(notes, scorer, 1.5).miss, 1);
});

test("the judgements come in note order, once per ended note", () => {
  const scorer = sungSong();
  assert.deepEqual(judgementsUpTo(notes, scorer), ["perfect", "great", "good", "miss"]);
  assert.deepEqual(judgementsUpTo(notes, scorer, 2), ["perfect", "great"]);
  assert.deepEqual(judgementsUpTo(notes, scorer, 0.5), []);
});

test("the judgements follow the scorer's latency", () => {
  const scorer = createScorer(notes, { latency: 0.5 });
  assert.deepEqual(judgementsUpTo(notes, scorer, 1.2), []);
  assert.deepEqual(judgementsUpTo(notes, scorer, 1.5), ["miss"]);
});

test("the tracker reports each note once, as it ends", () => {
  const scorer = sungSong();
  const tracker = createJudgementTracker(notes, scorer);
  assert.deepEqual(tracker.update(0.9), []);
  assert.deepEqual(tracker.update(1.01), [{ index: 0, judgement: "perfect" }]);
  assert.deepEqual(tracker.update(1.5), []);
  assert.deepEqual(tracker.update(4), [
    { index: 1, judgement: "great" },
    { index: 2, judgement: "good" },
    { index: 3, judgement: "miss" },
  ]);
  assert.deepEqual(tracker.update(4.5), []);
});

test("the tracker judges a note again after a seek back past its end", () => {
  const scorer = sungSong();
  const tracker = createJudgementTracker(notes, scorer);
  tracker.update(4);
  assert.deepEqual(tracker.update(0.5), []);
  assert.deepEqual(tracker.update(1.01), [{ index: 0, judgement: "perfect" }]);
});

test("reset lets the tracker report every note again", () => {
  const scorer = sungSong();
  const tracker = createJudgementTracker(notes, scorer);
  tracker.update(4);
  tracker.reset();
  assert.equal(tracker.update(4).length, 4);
});

test("the tracker follows the scorer's latency", () => {
  const tracker = createJudgementTracker(notes, createScorer(notes, { latency: 0.5 }));
  assert.deepEqual(tracker.update(1.2), []);
  assert.deepEqual(tracker.update(1.5), [{ index: 0, judgement: "miss" }]);
});

test("every judgement has a label, and a tally reads best first", () => {
  assert.deepEqual(JUDGEMENTS.map((j) => JUDGEMENT_LABELS[j]), ["Perfect", "Great", "Good", "Miss"]);
  assert.equal(formatTally({ perfect: 3, great: 2, good: 1, miss: 0 }), "Perfect 3 · Great 2 · Good 1 · Miss 0");
});
