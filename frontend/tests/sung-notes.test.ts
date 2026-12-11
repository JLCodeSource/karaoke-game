import { test } from "node:test";
import assert from "node:assert/strict";
import { LINE_MARGIN, sungNotes } from "../js/sung-notes.js";
import type { Line } from "../js/types.js";

const line = (start: number, end: number): Line => ({ start, end, text: "la" });
const lines = [line(10, 14), line(30, 34)];
const note = (start: number, duration = 1) => ({ pitch: 60, start, duration });
const starts = (notes: readonly { start: number }[]): number[] => notes.map((n) => n.start);

test("notes in the intro, a break or the outro are nobody's to sing", () => {
  const notes = [note(2), note(11), note(20), note(31), note(50)];
  assert.deepEqual(starts(sungNotes(notes, lines, { timed: true })), [11, 31]);
});

test("a note just before a line or running on just after it still belongs to it", () => {
  assert.equal(LINE_MARGIN, 0.5);
  const notes = [note(8.4), note(8.6), note(14.4), note(14.5), note(9, 3)];
  assert.deepEqual(starts(sungNotes(notes, lines, { timed: true })), [8.6, 14.4, 9]);
});

test("the lines count where they are heard, with the song's lyric offset", () => {
  const notes = [note(10), note(15)];
  assert.deepEqual(starts(sungNotes(notes, lines, { timed: true, offset: 2 })), [15]);
});

test("a song with no lyrics, or untimed ones, keeps all its notes", () => {
  const notes = [note(2), note(20)];
  assert.deepEqual(sungNotes(notes, [], { timed: true }), notes);
  assert.deepEqual(sungNotes(notes, lines, { timed: false }), notes);
});

test("lyrics that no note falls in are not timed to this song: every note stays", () => {
  // as seen from the server's alignment: every line squeezed into the first tenth of a second
  const squeezed = [line(0, 0.01), line(0.01, 0.02)];
  const notes = [note(1), note(2)];
  assert.deepEqual(sungNotes(notes, squeezed, { timed: true }), notes);
});

test("a line stamped to last through a solo ends when its words could have been sung", () => {
  // an LRC line with no end stamp lasts until the next one starts
  const long = [{ start: 10, end: 60, text: "paper lanterns drifting" }, line(60, 64)];
  const notes = [note(11), note(17, 3), note(19), note(40), note(61)];
  assert.deepEqual(starts(sungNotes(notes, long, { timed: true })), [11, 17, 61]);
});

test("a wordy line is given a second a word", () => {
  const wordy = [{ start: 10, end: 60, text: "one two three four five six seven eight nine ten eleven twelve" }];
  const notes = [note(11), note(21), note(30)];
  assert.deepEqual(starts(sungNotes(notes, wordy, { timed: true })), [11, 21]);
});
