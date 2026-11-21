// Cues before singing (pure): during a long wait before a line (the intro, or an instrumental break) show which line
// comes next and how long until it, then count 3, 2, 1 over its last three seconds.

export const MAX_CUE_CHARS = 60; // the cue quotes the start of the next line, not all of it
export const BREAK_SECONDS = 5; // a gap at least this long gets a cue
export const SETTLE_SECONDS = 1.5; // after a line ends, wait this long before cueing the next
const COUNT_FROM = 3;

function shorten(text, max = MAX_CUE_CHARS) {
  if (text.length <= max) return text;
  const cut = text.slice(0, max);
  return `${cut.slice(0, cut.lastIndexOf(" ") > max / 2 ? cut.lastIndexOf(" ") : max)}\u2026`;
}

/** Index of the first line starting after t, or -1. Lines are sorted by start. */
function nextLine(lines, t) {
  return lines.findIndex((line) => line.start > t);
}

/**
 * What to show at song time t: null, or { next, text, seconds, count } where seconds is the whole seconds until the
 * next line starts and count is 3, 2 or 1 during the last three seconds (null before that).
 */
export function cueAt(lines, t, { breakSeconds = BREAK_SECONDS, settle = SETTLE_SECONDS } = {}) {
  const next = nextLine(lines, t);
  if (next < 0) return null;
  const previousEnd = next > 0 ? lines[next - 1].end : 0;
  if (t < previousEnd) return null; // still singing
  const gap = lines[next].start - previousEnd;
  if (gap < breakSeconds && next > 0) return null;
  if (next > 0 && t < previousEnd + settle) return null;
  const remaining = lines[next].start - t;
  const count = remaining <= COUNT_FROM ? Math.ceil(remaining) : null;
  return { next, text: shorten(lines[next].text), seconds: Math.ceil(remaining), count };
}
