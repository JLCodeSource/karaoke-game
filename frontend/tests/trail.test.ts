import { test } from "node:test";
import assert from "node:assert/strict";
import { must } from "./helpers.ts";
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
  trail.add(1.15, null, { note: 0, error: undefined, target: 60 });
  trail.add(1.2, 60, { note: 0, error: 0, target: 60 });
  const runs = trail.runs(0, 5);
  assert.deepEqual(runs.map((r) => r.status), ["hit", "close", "hit"]);
  assert.deepEqual(runs[1]?.points.map((p) => p.t), [1.05, 1.1], "joined to the previous run");
  assert.deepEqual(runs[2]?.points.map((p) => p.t), [1.2], "not joined across the silence");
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
