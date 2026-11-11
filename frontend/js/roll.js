// Piano-roll geometry (pure) and a canvas renderer.

export const DEFAULTS = { pxPerSec: 120, playheadFrac: 0.25, padPitches: 2 };

/** Pitch range [lo, hi] covering all notes, padded; sensible default when empty. */
export function pitchRange(notes, pad = DEFAULTS.padPitches) {
  if (!notes.length) return { lo: 48, hi: 72 };
  let lo = Infinity;
  let hi = -Infinity;
  for (const n of notes) {
    lo = Math.min(lo, n.pitch);
    hi = Math.max(hi, n.pitch);
  }
  lo -= pad;
  hi += pad;
  if (hi - lo < 12) hi = lo + 12;
  return { lo, hi };
}

/** Notes overlapping the window visible at time t. */
export function visibleNotes(notes, t, width, { pxPerSec = DEFAULTS.pxPerSec, playheadFrac = DEFAULTS.playheadFrac } = {}) {
  const tStart = t - (width * playheadFrac) / pxPerSec;
  const tEnd = t + (width * (1 - playheadFrac)) / pxPerSec;
  return notes.filter((n) => n.start + n.duration >= tStart && n.start <= tEnd);
}

/** Pixel rectangle of a note at time t. Higher pitch => smaller y. */
export function noteRect(note, t, { width, height, lo, hi, pxPerSec = DEFAULTS.pxPerSec, playheadFrac = DEFAULTS.playheadFrac }) {
  const rows = hi - lo + 1;
  const rowH = height / rows;
  const px = width * playheadFrac;
  return {
    x: px + (note.start - t) * pxPerSec,
    y: height - (note.pitch - lo + 1) * rowH,
    w: Math.max(2, note.duration * pxPerSec),
    h: Math.max(2, rowH - 1),
  };
}

const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
export const pitchName = (p) => `${NAMES[((p % 12) + 12) % 12]}${Math.floor(p / 12) - 1}`;

/** Draw the roll to a 2D context. `colors` are CSS strings. */
export function drawRoll(ctx, notes, t, { width, height, colors = {}, range, ...opts }) {
  const c = { bg: "#111827", grid: "#1f2937", note: "#818cf8", active: "#f472b6", playhead: "#fbbf24", text: "#6b7280", ...colors };
  const { lo, hi } = range ?? pitchRange(notes);
  const geom = { width, height, lo, hi, ...opts };
  ctx.fillStyle = c.bg;
  ctx.fillRect(0, 0, width, height);
  const rowH = height / (hi - lo + 1);
  ctx.font = "10px sans-serif";
  for (let p = lo; p <= hi; p++) {
    const y = height - (p - lo + 1) * rowH;
    if (p % 12 === 0) {
      ctx.fillStyle = c.grid;
      ctx.fillRect(0, y, width, rowH);
      ctx.fillStyle = c.text;
      ctx.fillText(pitchName(p), 4, y + rowH - 2);
    }
  }
  for (const n of visibleNotes(notes, t, width, opts)) {
    const r = noteRect(n, t, geom);
    ctx.fillStyle = n.start <= t && t < n.start + n.duration ? c.active : c.note;
    ctx.fillRect(r.x, r.y, r.w, r.h);
  }
  const px = width * (opts.playheadFrac ?? DEFAULTS.playheadFrac);
  ctx.fillStyle = c.playhead;
  ctx.fillRect(px - 1, 0, 2, height);
}
