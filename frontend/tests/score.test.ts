import { test } from "node:test";
import assert from "node:assert/strict";
import { createScorer, formatCounts, pitchError, gradeFor, noteAt, hzToMidi, midiName, type Scorer } from "../js/score.js";
import { must } from "./helpers.ts";

const melody = [
  { pitch: 60, start: 1, duration: 1 },
  { pitch: 64, start: 2, duration: 1 },
  { pitch: 67, start: 3, duration: 1 },
];
/** Sing `fn(t)` (a pitch or null) every 20 ms between t0 and t1. */
function sing(scorer: Scorer, t0: number, t1: number, fn: (t: number) => number | null): void {
  for (let t = t0; t < t1 - 1e-9; t += 0.02) scorer.addSample(Number(t.toFixed(3)), fn(t));
}

test("hzToMidi and midiName", () => {
  assert.equal(hzToMidi(440), 69);
  assert.ok(Math.abs(must(hzToMidi(261.6256)) - 60) < 1e-3);
  assert.equal(hzToMidi(0), null);
  assert.equal(midiName(60), "C4");
  assert.equal(midiName(61.4), "C#4");
});

test("pitchError folds octaves only when forgiving", () => {
  assert.equal(pitchError(72.3, 60, true).toFixed(1), "0.3");
  assert.equal(pitchError(48.3, 60, true).toFixed(1), "0.3");
  assert.equal(pitchError(72.3, 60, false).toFixed(1), "12.3");
  assert.equal(pitchError(59.5, 60), -0.5);
});

test("gradeFor thresholds", () => {
  assert.deepEqual([1, 0.85, 0.6, 0.35, 0.34, 0].map((c) => gradeFor(c)), ["perfect", "perfect", "good", "ok", "miss", "miss"]);
});

test("noteAt finds the sounding note, none in gaps", () => {
  assert.equal(noteAt(melody, 0.5), -1);
  assert.equal(noteAt(melody, 1.5), 0);
  assert.equal(noteAt(melody, 3.99), 2);
  assert.equal(noteAt(melody, 4.5), -1);
});

test("singing every note in tune scores 100 and every note is perfect", () => {
  const s = createScorer(melody);
  sing(s, 0.5, 4.5, (t) => melody[noteAt(melody, t)]?.pitch ?? null);
  const r = s.summary();
  assert.equal(r.score, 100);
  assert.deepEqual(r.counts, { perfect: 3, good: 0, ok: 0, miss: 0 });
  assert.equal(r.bestStreak, 3);
});

test("silence scores 0 and every note is a miss", () => {
  const s = createScorer(melody);
  sing(s, 0.5, 4.5, () => null);
  const r = s.summary();
  assert.equal(r.score, 0);
  assert.equal(r.counts.miss, 3);
  assert.equal(r.bestStreak, 0);
});

test("a constant wrong pitch scores nothing; within tolerance scores", () => {
  const wrong = createScorer(melody);
  sing(wrong, 1, 4, () => 61.5); // 1.5 semitones off the first note, far from the others
  assert.ok(wrong.summary().score < 40);
  const near = createScorer(melody);
  sing(near, 1, 2, () => 60.8);
  assert.equal(near.noteResult(0).grade, "perfect");
  assert.ok(Math.abs(must(near.noteResult(0).meanError) - 0.8) < 1e-6);
});

test("octave forgiveness: singing an octave low still hits, unless switched off", () => {
  const forgiving = createScorer(melody);
  sing(forgiving, 1, 2, () => 48);
  assert.equal(forgiving.noteResult(0).grade, "perfect");
  const strict = createScorer(melody, { octaveForgiving: false });
  sing(strict, 1, 2, () => 48);
  assert.equal(strict.noteResult(0).grade, "miss");
});

test("partial coverage gives partial credit and a middling grade", () => {
  const s = createScorer(melody);
  sing(s, 1, 1.7, () => 60); // 70% of the first note
  const r = s.noteResult(0);
  assert.ok(r.coverage > 0.65 && r.coverage < 0.75);
  assert.equal(r.grade, "good");
});

test("latency shifts samples: a singer one beat-fraction late is scored as on time", () => {
  const late = 0.25;
  const s = createScorer(melody, { latency: late });
  sing(s, 1 + late, 2 + late, () => 60); // sings note 0 but 250 ms late
  assert.equal(s.noteResult(0).grade, "perfect");
  const unaware = createScorer(melody);
  sing(unaware, 1 + late, 2 + late, () => 60);
  assert.notEqual(unaware.noteResult(0).grade, "perfect");
});

test("a long gap between samples counts for at most maxStep", () => {
  const s = createScorer(melody);
  s.addSample(1, 60);
  s.addSample(1.9, 60); // the capture stalled for 0.9 s
  assert.ok(s.noteResult(0).coverage <= 0.101);
});

test("a seek backwards does not credit time", () => {
  const s = createScorer(melody);
  sing(s, 1, 1.5, () => 60);
  const before = s.noteResult(0).coverage;
  s.addSample(1.0, 60); // jumped back
  assert.equal(s.noteResult(0).coverage, before);
});

test("live summary only counts the part of the melody that has played", () => {
  const s = createScorer(melody);
  sing(s, 1, 2, () => 60);
  assert.ok(s.summary(2).score >= 97); // the first sample of a run has no duration yet
  sing(s, 2, 3, () => null);
  assert.ok(Math.abs(s.summary(3).score - 49) <= 2);
  assert.equal(s.summary(0.5).score, 0);
});

test("grades(t) marks notes pending until they have been sung through", () => {
  const s = createScorer(melody);
  sing(s, 1, 2, () => 60);
  assert.deepEqual(s.grades(1.5), ["perfect", "pending", "pending"]);
  assert.deepEqual(s.grades(3.5), ["perfect", "miss", "pending"]);
});

test("reset clears everything", () => {
  const s = createScorer(melody);
  sing(s, 1, 4, (t) => must(melody[noteAt(melody, t)]).pitch);
  s.reset();
  assert.equal(s.summary().score, 0);
  assert.equal(s.noteResult(0).coverage, 0);
});

test("streak resets on a miss", () => {
  const s = createScorer(melody);
  sing(s, 1, 2, () => 60);
  sing(s, 2, 3, () => null);
  sing(s, 3, 4, () => 67);
  assert.equal(s.summary().bestStreak, 1);
});

test("addSample reports the note's pitch as the target, sung or not", () => {
  const s = createScorer([{ pitch: 64, start: 0, duration: 1 }]);
  assert.equal(s.addSample(0.5, 52)?.target, 64);
  assert.equal(s.addSample(0.6, null)?.target, 64);
  assert.equal(s.addSample(5, 64), null);
});

test("asking for the summary during the song does not break the streak", () => {
  const notes = [0, 1, 2, 3, 4, 5, 6].map((i) => ({ pitch: 60, start: i * 0.5, duration: 0.4 }));
  const s = createScorer(notes);
  for (let t = 0; t < 3.5; t += 0.025) {
    const i = notes.findIndex((n) => n.start <= t && t < n.start + n.duration);
    s.addSample(t, i >= 0 && i !== 4 ? 60.2 : null); // the fifth note is not sung
    s.summary(t); // the player asks every frame
  }
  const r = s.summary();
  assert.equal(r.counts.miss, 1);
  assert.equal(r.bestStreak, 4);
});

test("formatCounts names each grade's count and the longest streak", () => {
  const summary = { score: 71, notesDone: 10, counts: { perfect: 4, good: 3, ok: 2, miss: 1 }, bestStreak: 6 };
  assert.equal(formatCounts(summary), "4 perfect, 3 good, 2 ok, 1 missed - longest streak 6");
});
