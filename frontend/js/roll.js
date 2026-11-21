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

/** Colour of a note once it has been graded (see score.js); "pending" notes use the normal colours. */
export const GRADE_COLORS = { perfect: "#34d399", good: "#a3e635", ok: "#facc15", miss: "#6b7280" };

/** Colours of the singer's trail (see trail.js): on target, close, off, and between notes. */
export const TRAIL_COLORS = { hit: "#34d399", close: "#fbbf24", off: "#f87171", free: "#9ca3af" };

/** Draw trail paths (from trail.js trailPath) as lines. */
/** The ghost line (your best attempt) is drawn faint, under your live line. */
export const GHOST_COLORS = { ghost: "rgba(226, 232, 240, 0.35)" };

export function drawTrail(ctx, paths, colors = TRAIL_COLORS, outline = "#0b1020") {
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const trace = (p) => {
    ctx.beginPath();
    p.points.forEach((pt, i) => (i ? ctx.lineTo(pt.x, pt.y) : ctx.moveTo(pt.x, pt.y)));
    if (p.points.length === 1) ctx.lineTo(p.points[0].x + 1, p.points[0].y);
  };
  // a dark outline first, so the line stands out on top of notes of the same colour
  if (outline) {
    ctx.lineWidth = 6;
    ctx.strokeStyle = outline;
    for (const p of paths) {
      trace(p);
      ctx.stroke();
    }
  }
  ctx.lineWidth = 3;
  for (const p of paths) {
    ctx.strokeStyle = colors[p.status] ?? colors.free;
    trace(p);
    ctx.stroke();
  }
}

/**
 * Draw the roll to a 2D context. `colors` are CSS strings. Optional scoring overlays: `grades` (one grade per
 * note, as scorer.grades(t) returns) recolours notes, and `singer` ({ midi }) draws the sung pitch at the playhead.
 */
export function drawRoll(ctx, notes, t, { width, height, colors = {}, range, grades, singer, trail, ghost, ...opts }) {
  const c = { bg: "#111827", grid: "#1f2937", note: "#818cf8", active: "#f472b6", playhead: "#fbbf24", text: "#6b7280", singer: "#f9fafb", ...colors };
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
    const grade = grades?.[notes.indexOf(n)];
    ctx.fillStyle = grade && grade !== "pending" ? GRADE_COLORS[grade] : n.start <= t && t < n.start + n.duration ? c.active : c.note;
    ctx.fillRect(r.x, r.y, r.w, r.h);
  }
  if (ghost) drawTrail(ctx, ghost, GHOST_COLORS, null);
  if (trail) drawTrail(ctx, trail);
  const px = width * (opts.playheadFrac ?? DEFAULTS.playheadFrac);
  ctx.fillStyle = c.playhead;
  ctx.fillRect(px - 1, 0, 2, height);
  if (singer && Number.isFinite(singer.midi)) {
    const rowH = height / (hi - lo + 1);
    const y = height - (singer.midi - lo + 0.5) * rowH; // fractional pitch: the dot slides between rows
    ctx.fillStyle = c.singer;
    ctx.beginPath();
    ctx.arc(px, Math.max(4, Math.min(height - 4, y)), 5, 0, 2 * Math.PI);
    ctx.fill();
  }
}
