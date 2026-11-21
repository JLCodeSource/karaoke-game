// Practice loop (pure: no DOM). Repeat a run of lyric lines: playback starts a short lead-in before the first
// line, and once the last note (plus the singer's latency and a short tail) has passed, the pass is scored on its
// own and playback goes back to the lead-in. Speed is the media element's own playbackRate (pitch is kept).

import { linesOfNotes, percentOf } from "./line-score.js";

export const LEAD_IN = 2; // seconds played before the loop's first line
export const TAIL = 0.4; // seconds after the last note before going round again
export const SPEEDS = [1, 0.9, 0.8, 0.7, 0.6, 0.5];

/** The loop over lines first..last (either order): its time span, covering words and notes, and its notes. */
export function loopFor(lines, notes, first, last = first) {
  const [a, b] = first <= last ? [first, last] : [last, first];
  const members = linesOfNotes(notes, lines).slice(a, b + 1).flat();
  const noteEnd = members.length ? Math.max(...members.map((i) => notes[i].start + notes[i].duration)) : -Infinity;
  return { first: a, last: b, start: lines[a].start, end: Math.max(lines[b].end, noteEnd), notes: members };
}

export const playFrom = (loop) => Math.max(0, loop.start - LEAD_IN);

export const describeLoop = (loop) => (loop.first === loop.last ? `line ${loop.first + 1}` : `lines ${loop.first + 1}-${loop.last + 1}`);

export function createPractice(scorer, notes, lines) {
  let loop = null;
  let passes = [];

  const begin = (next) => {
    loop = next;
    passes = [];
    scorer.forget(loop.notes);
  };

  return {
    loop: () => loop,
    passes: () => passes.slice(),
    set: begin,
    /** Stretch the loop to take in another line. */
    extend(index) {
      if (!loop) return begin(loopFor(lines, notes, index));
      return begin(loopFor(lines, notes, Math.min(loop.first, index), Math.max(loop.last, index)));
    },
    clear() {
      loop = null;
      passes = [];
    },
    /** Call with the song time on every tick; at the end of a pass returns { seekTo, pass, percent, best }. */
    tick(t) {
      if (!loop || t - scorer.options.latency < loop.end + TAIL) return null;
      const percent = percentOf(loop.notes, notes, scorer);
      passes.push(percent);
      scorer.forget(loop.notes);
      return { seekTo: playFrom(loop), pass: passes.length, percent, best: Math.max(...passes) };
    },
  };
}
