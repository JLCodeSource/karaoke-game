import type { Line } from "./types.js";

// Cues before singing (pure): during a long wait before a line (the intro, or an instrumental break) show which line
// comes next and how long until it, then count 3, 2, 1 over its last three seconds.

const MAX_CUE_CHARS = 60; // the cue quotes the start of the next line, not all of it
const BREAK_SECONDS = 5; // a gap at least this long gets a cue
const SETTLE_SECONDS = 1.5; // after a line ends, wait this long before cueing the next
const COUNT_FROM = 3;

function shorten(text: string, max = MAX_CUE_CHARS): string {
  if (text.length <= max) return text;
  const cut = text.slice(0, max);
  return `${cut.slice(0, cut.lastIndexOf(" ") > max / 2 ? cut.lastIndexOf(" ") : max)}\u2026`;
}

/** Index of the first line starting after t, or -1. Lines are sorted by start. */
function nextLine(lines: readonly Line[], t: number): number {
  return lines.findIndex((line) => line.start > t);
}

export interface Cue {
  next: number;
  text: string;
  seconds: number;
  count: number | null;
}

export interface CueOptions {
  breakSeconds?: number;
  settle?: number;
}

/**
 * What to show at song time t: null, or { next, text, seconds, count } where seconds is the whole seconds until the
 * next line starts and count is 3, 2 or 1 during the last three seconds (null before that).
 */
export function cueAt(
  lines: readonly Line[],
  t: number,
  { breakSeconds = BREAK_SECONDS, settle = SETTLE_SECONDS }: CueOptions = {},
): Cue | null {
  const upcoming = lines[nextLine(lines, t)];
  if (!upcoming) return null;
  const next = nextLine(lines, t);
  const previousEnd = lines[next - 1]?.end ?? 0;
  if (next > 0 && t < previousEnd) return null; // still singing; before the first line t may be below 0 (lyric offset)
  const gap = upcoming.start - previousEnd;
  if (gap < breakSeconds && next > 0) return null;
  if (next > 0 && t < previousEnd + settle) return null;
  const remaining = upcoming.start - t;
  const count = remaining <= COUNT_FROM ? Math.ceil(remaining) : null;
  return { next, text: shorten(upcoming.text), seconds: Math.ceil(remaining), count };
}
