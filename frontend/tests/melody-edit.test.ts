import { test } from "node:test";
import assert from "node:assert/strict";
import { analysePitch, createEditor, suspectNotes } from "../js/melody-edit.js";
import { must } from "./helpers.ts";

const notes = () => [
  { pitch: 60, start: 1, duration: 0.5 },
  { pitch: 72, start: 1.6, duration: 0.3 },
  { pitch: 62, start: 2, duration: 0.5 },
];

test("pick the note under a point: the right time, the nearest pitch", () => {
  const ed = createEditor(notes());
  assert.equal(ed.noteAt(1.2, 60.4), 0);
  assert.equal(ed.noteAt(1.7, 71), 1);
  assert.equal(ed.noteAt(1.7, 60), -1, "too far from its pitch");
  assert.equal(ed.noteAt(5, 60), -1);
});

test("delete, move and undo, without changing the notes given", () => {
  const given = notes();
  const ed = createEditor(given);
  ed.select(1);
  ed.remove();
  assert.deepEqual(ed.notes().map((n) => n.pitch), [60, 62]);
  assert.equal(ed.selected(), -1);
  ed.select(0);
  ed.move(-12);
  ed.move(1);
  assert.equal(ed.notes()[0]?.pitch, 49);
  assert.equal(ed.changes(), 3);
  ed.undo();
  assert.equal(ed.notes()[0]?.pitch, 48);
  ed.undo();
  ed.undo();
  assert.deepEqual(ed.notes(), given, "back to the start");
  assert.equal(ed.changes(), 0);
  assert.equal(given.length, 3, "the original array is untouched");
  ed.undo(); // nothing left: no error
});

test("moves stay within MIDI and need a selection", () => {
  const ed = createEditor([{ pitch: 126, start: 0, duration: 1 }]);
  ed.move(1);
  assert.equal(ed.changes(), 0, "nothing selected");
  ed.select(0);
  ed.move(5);
  assert.equal(ed.notes()[0]?.pitch, 127);
});

test("the vocal's pitch, frame by frame", () => {
  const rate = 8000;
  const samples = new Float32Array(rate); // 1 s: half silence, half a 220 Hz tone
  for (let i = rate / 2; i < rate; i++) samples[i] = 0.5 * Math.sin((2 * Math.PI * 220 * i) / rate);
  const curve = analysePitch(samples, rate, { frame: 1024, hop: 512 });
  assert.ok(curve.length > 10);
  assert.equal(curve[0]?.midi, null, "silence");
  const voiced = curve.filter((p): p is { t: number; midi: number } => p.midi !== null);
  assert.ok(voiced.length > 3);
  const last = must(voiced[voiced.length - 1]);
  assert.ok(Math.abs(last.midi - 57) < 0.2, "220 Hz is A3, MIDI 57");
  assert.ok(Math.abs(last.t - 0.94) < 0.1, "times are frame centres");
});

test("suspect notes: the vocal sits far from the note most of the time", () => {
  const curve = [];
  for (let t = 1; t < 1.5; t += 0.05) curve.push({ t, midi: 60.2 }); // note 0 agrees
  for (let t = 1.6; t < 1.9; t += 0.05) curve.push({ t, midi: 60.1 }); // note 1 is an octave off
  for (let t = 2; t < 2.5; t += 0.05) curve.push({ t, midi: 66 }); // note 2 is 4 semitones off
  assert.deepEqual(suspectNotes(notes(), curve), [2], "octave slips are not suspects: scoring forgives them");
  assert.deepEqual(suspectNotes(notes(), []), []);
});
