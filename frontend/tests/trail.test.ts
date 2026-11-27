import { test } from "node:test";
import assert from "node:assert/strict";
import { must } from "./helpers.ts";
import { createTraceBuffer, framesOf } from "../js/pitch-trace.js";
import { classify, createTrail, foldInto, trailPath } from "../js/trail.js";

test("classify: on target, close, off, silent", () => {
  assert.equal(classify(0.3, 1), "hit");
  assert.equal(classify(-1.5, 1), "close");
  assert.equal(classify(3, 1), "off");
  assert.equal(classify(undefined, 1), null);
});

test("foldInto puts a pitch sung an octave away next to the target", () => {
  assert.equal(foldInto(48.2, 60), 60.2);
  assert.equal(foldInto(73, 60), 61);
  assert.equal(foldInto(65, 60), 65);
});

test("the trail folds into the note's octave, or keeps raw pitch when folding is off", () => {
  const trail = createTrail();
  trail.add(1, 48, { note: 0, error: 0, target: 60 });
  assert.equal(trail.samples()[0]?.midi, 60);
  const raw = createTrail({ octaveForgiving: false });
  raw.add(1, 48, { note: 0, error: -12, target: 60 });
  assert.equal(raw.samples()[0]?.midi, 48);
  assert.equal(raw.samples()[0]?.status, "off");
});

test("between notes the pitch is folded next to the last target and drawn neutral", () => {
  const trail = createTrail();
  trail.add(1, 62, { note: 0, error: 2, target: 60 });
  trail.add(2, 75, null);
  const s = trail.samples();
  assert.equal(s[1]?.midi, 63);
  assert.equal(s[1]?.status, "free");
});

test("silence breaks the line; a status change starts a new run joined to the last point", () => {
  const trail = createTrail();
  trail.add(1.0, 60, { note: 0, error: 0, target: 60 });
  trail.add(1.05, 60.2, { note: 0, error: 0.2, target: 60 });
  trail.add(1.1, 62, { note: 0, error: 2, target: 60 });
  trail.add(1.3, null, { note: 0, error: undefined, target: 60 }); // longer than the hold, so it really breaks the line
  trail.add(1.35, 60, { note: 0, error: 0, target: 60 });
  const runs = trail.runs(0, 5);
  assert.deepEqual(runs.map((r) => r.status), ["hit", "close", "hit"]);
  assert.deepEqual(runs[1]?.points.map((p) => p.t), [1.05, 1.1], "joined to the previous run");
  assert.deepEqual(runs[2]?.points.map((p) => p.t), [1.35], "not joined across the silence");
});

test("a long gap between samples breaks the line", () => {
  const trail = createTrail({ maxGap: 0.15 });
  trail.add(1, 60, { note: 0, error: 0, target: 60 });
  trail.add(1.5, 60, { note: 0, error: 0, target: 60 });
  assert.equal(trail.runs(0, 5).length, 2);
});

test("runs only cover the window asked for, and old samples are dropped", () => {
  const trail = createTrail({ keepSeconds: 2 });
  for (let t = 0; t <= 5; t += 0.05) trail.add(Number(t.toFixed(2)), 60, { note: 0, error: 0, target: 60 });
  assert.ok((trail.samples()[0]?.t ?? 0) >= 3 - 1e-9, "older than keepSeconds is gone");
  const runs = trail.runs(4, 4.5);
  assert.ok(runs.every((r) => r.points.every((p) => p.t >= 3.85 - 1e-9 && p.t <= 4.65 + 1e-9)), "the window plus one gap either side");
  assert.ok(runs.length > 0);
});

test("going back in time (a seek) drops what came after", () => {
  const trail = createTrail();
  for (const t of [1, 1.05, 1.1, 1.15]) trail.add(t, 60, { note: 0, error: 0, target: 60 });
  trail.add(1.05, 61, { note: 0, error: 1, target: 60 });
  assert.deepEqual(trail.samples().map((s) => s.t), [1, 1.05]);
  trail.reset();
  assert.equal(trail.samples().length, 0);
});

test("trailPath maps runs to pixels with the roll's geometry", () => {
  const geom = { width: 1000, height: 250, lo: 60, hi: 84, pxPerSec: 100, playheadFrac: 0.25 };
  const path = must(trailPath([{ status: "hit", points: [{ t: 4, midi: 60 }, { t: 5, midi: 72 }] }], 5, geom)[0]);
  assert.equal(path.status, "hit");
  assert.deepEqual(path.points[1]?.x, 250, "the newest point is on the playhead");
  assert.equal(path.points[0]?.x, 150);
  assert.ok((path.points[1]?.y ?? 0) < (path.points[0]?.y ?? 0), "higher pitch is higher");
});

// pf-7ct: the singer sits ~6 semitones off the target, on the fold boundary; the display must not flip octaves.
const NOTE = { note: 0, error: 0, target: 72 };

test("a pitch wobbling on the octave-fold boundary keeps one octave", () => {
  const trail = createTrail();
  for (let i = 0; i < 100; i++) {
    const wobble = (i % 2 === 0 ? 0.3 : -0.3) + 0.1 * Math.sin(i); // 65.7..66.3: either side of target - 6
    trail.add(i * 0.01, 66 + wobble, NOTE);
  }
  const shown = trail.samples().map((s) => must(s.midi));
  assert.ok(Math.max(...shown) - Math.min(...shown) < 1, `spread ${Math.max(...shown) - Math.min(...shown)}`);
});

test("a steady pitch stays within a semitone of itself whatever side of the boundary it sits", () => {
  const trail = createTrail();
  const raw = [65.8, 66.2, 65.9, 66.1, 65.95, 66.3, 65.7];
  raw.forEach((m, i) => trail.add(i * 0.01, m, NOTE));
  const shown = trail.samples().map((s) => must(s.midi));
  shown.forEach((m) => assert.ok(Math.abs(m - must(shown[0])) < 1));
});

test("a real glide through the fold still follows the singer, switching octave once", () => {
  const trail = createTrail();
  let flips = 0;
  let prev: number | null = null;
  for (let i = 0; i < 200; i++) {
    const raw = 62 + i * 0.05; // rises 10 semitones over 2 s, past the +/-6 boundary and beyond
    trail.add(i * 0.01, raw, NOTE);
    const m = must(trail.last()?.midi);
    if (prev !== null && Math.abs(m - prev) > 6) flips++;
    prev = m;
  }
  assert.ok(flips <= 1, `flips ${flips}`);
  assert.ok(Math.abs(must(trail.last()?.midi) - 72) <= 6);
});

test("a short unvoiced gap holds the last shown note; a long one breaks the line", () => {
  const trail = createTrail();
  trail.add(0, 70, NOTE);
  trail.add(0.05, null, NOTE);
  trail.add(0.1, null, NOTE);
  trail.add(0.12, 70.2, NOTE);
  assert.deepEqual(trail.samples().map((s) => s.midi), [70, 70, 70, 70.2]);
  assert.equal(trail.runs(0, 1).length, 1);
  const long = createTrail();
  long.add(0, 70, NOTE);
  long.add(0.2, null, NOTE);
  assert.equal(long.samples()[1]?.midi, null);
});

test("the octave choice resets after a long silence", () => {
  const trail = createTrail();
  trail.add(0, 66.2, NOTE); // shown as is: 5.8 below the target
  trail.add(1, null, NOTE);
  trail.add(2, 65.9, NOTE); // 6.1 below; with the choice forgotten the nearer octave (77.9) wins
  assert.equal(trail.last()?.midi, 77.9);
});

test("status follows the note as shown, so the colour matches the line", () => {
  const trail = createTrail();
  trail.add(0, 60.2, { note: 0, error: 0.2, target: 60 });
  trail.add(0.01, 65.8, { note: 0, error: 0.1, target: 72 }); // the scorer folds on its own; the line stays at 65.8
  assert.equal(trail.last()?.status, "off");
});

/** A synthetic phone trace: 10 ms frames of a steady note near target - 6, voiced in runs split by 50-120 ms dropouts. */
function stapleTrace() {
  const buffer = createTraceBuffer({ now: () => Date.UTC(2026, 10, 26) });
  const gaps = [5, 8, 12, 6, 10, 9];
  let i = 0;
  for (const gap of gaps) {
    for (let k = 0; k < 30; k++, i++) {
      const midi = 66 + 0.35 * Math.sin(i * 1.7);
      buffer.record({ t: i * 10, source: "phone", detector: "mpm", hz: 440 * 2 ** ((midi - 69) / 12), clarity: 1, rms: 0.05, voiced: true, smoothedHz: null, shownMidi: null, targetMidi: 72, songTime: i / 100 });
    }
    for (let k = 0; k < gap; k++, i++) buffer.record({ t: i * 10, source: "phone", detector: "mpm", hz: null, clarity: 0, rms: 0.001, voiced: false, smoothedHz: null, shownMidi: null, targetMidi: 72, songTime: i / 100 });
  }
  return buffer.snapshot();
}

test("replaying a synthetic staple trace through the trail gives one steady, unbroken line", () => {
  const trail = createTrail();
  for (const f of framesOf(stapleTrace())) trail.add(f.t / 1000, f.hz === null ? null : 69 + 12 * Math.log2(f.hz / 440), NOTE);
  const shown = trail.samples().filter((s) => s.midi !== null).map((s) => must(s.midi));
  assert.ok(Math.max(...shown) - Math.min(...shown) < 1, "stays within a semitone");
  assert.equal(trail.runs(0, 100).length, 1, "the 50-120 ms dropouts do not break the line");
});

// pf-7ct review: the real trace still flipped mid-phrase; the singer wobbles -5..-7 around one target.
test("a +/-1 wobble around target - 6 with a constant target never flips the octave", () => {
  const trail = createTrail();
  for (let i = 0; i < 300; i++) trail.add(i * 0.01, 66 + Math.sin(i * 0.3) * 1.1, NOTE);
  const shown = trail.samples().map((s) => must(s.midi));
  for (let i = 1; i < shown.length; i++) assert.ok(Math.abs(must(shown[i]) - must(shown[i - 1])) < 2, `jump at ${i}`);
});

test("a rest with no target in mid-phrase keeps the octave when the target returns", () => {
  const trail = createTrail();
  for (let i = 0; i < 50; i++) trail.add(i * 0.01, 65.6, NOTE); // shown as is
  for (let i = 50; i < 100; i++) trail.add(i * 0.01, 65.6, null); // between notes
  for (let i = 100; i < 150; i++) trail.add(i * 0.01, 65.6, { note: 1, error: 0, target: 71.5 }); // 5.9 below the next target
  const shown = trail.samples().map((s) => must(s.midi));
  assert.ok(Math.max(...shown) - Math.min(...shown) < 1, `spread ${Math.max(...shown) - Math.min(...shown)}`);
});

test("a rest with no target does not make the line jump to the raw octave", () => {
  const trail = createTrail();
  trail.add(0, 54.2, NOTE); // 6 semitones either way from 72? no: shown 66.2, an octave up
  trail.add(0.01, 54.3, null);
  assert.ok(Math.abs(must(trail.last()?.midi) - 66.3) < 0.01, `shown ${trail.last()?.midi}`);
});
