// Piano-roll geometry (pure) and a canvas renderer.

import { drawBackdrop, type Scene } from "./backdrop.js";
import { noteEnd, type Grade } from "./score.js";
import type { Note } from "./types.js";

export const DEFAULTS = { pxPerSec: 120, playheadFrac: 0.25, padPitches: 2 };

export interface ViewOptions {
  pxPerSec?: number;
  playheadFrac?: number;
}

export interface Geometry extends ViewOptions {
  width: number;
  height: number;
  lo: number;
  hi: number;
}

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** A coloured line to draw on the roll: points in pixels (see trail.js trailPath). */
export interface PathRun {
  status: string;
  points: { x: number; y: number }[];
}

export interface RollColors {
  bg: string;
  grid: string;
  note: string;
  active: string;
  playhead: string;
  text: string;
  singer: string;
  other: string;
}

export interface RollOptions extends ViewOptions {
  width: number;
  height: number;
  colors?: Partial<RollColors>;
  range?: { lo: number; hi: number };
  grades?: readonly (Grade | "pending")[];
  singer?: { midi: number | null } | null;
  trail?: readonly PathRun[] | null;
  /** The other singers, each drawn in the one `other` colour so the lines can be told apart. */
  others?: readonly { midi: number | null; trail: readonly PathRun[] }[];
  ghost?: readonly PathRun[] | null;
  padPitches?: number;
  /** A parallax scene behind the notes (backdrop.ts), held still for reduced motion. */
  scene?: Scene | null;
}

/** Pitch range [lo, hi] covering all notes, padded; sensible default when empty. */
export function pitchRange(notes: readonly Note[], pad = DEFAULTS.padPitches): { lo: number; hi: number } {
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
export function visibleNotes(notes: readonly Note[], t: number, width: number, view: ViewOptions = {}): Note[] {
  return notes.filter(onScreen(t, width, view));
}

/** Whether a note overlaps the window visible at time t. */
function onScreen(t: number, width: number, { pxPerSec = DEFAULTS.pxPerSec, playheadFrac = DEFAULTS.playheadFrac }: ViewOptions): (n: Note) => boolean {
  const tStart = t - (width * playheadFrac) / pxPerSec;
  const tEnd = t + (width * (1 - playheadFrac)) / pxPerSec;
  return (n) => noteEnd(n) >= tStart && n.start <= tEnd;
}

/** Pixel rectangle of a note at time t. Higher pitch => smaller y. */
export function noteRect(note: Note, t: number, { width, height, lo, hi, pxPerSec = DEFAULTS.pxPerSec, playheadFrac = DEFAULTS.playheadFrac }: Geometry): Rect {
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
export const pitchName = (p: number): string => `${NAMES[((p % 12) + 12) % 12] ?? "?"}${Math.floor(p / 12) - 1}`;

/** Colour of a note once it has been graded (see score.js); "pending" notes use the normal colours. */
const GRADE_COLORS: Record<Grade, string> = { perfect: "#34d399", good: "#a3e635", ok: "#facc15", miss: "#6b7280" };

/** Colours of the singer's trail (see trail.js): on target, close, off, and between notes. */
export const TRAIL_COLORS: Record<string, string> & { free: string } = { hit: "#34d399", close: "#fbbf24", off: "#f87171", free: "#9ca3af" };

/** The ghost line (your best attempt) is drawn faint, under your live line. */
const GHOST_COLORS: Record<string, string> & { free?: string } = { ghost: "rgba(226, 232, 240, 0.35)" };

/** Draw trail paths (from trail.js trailPath) as lines. */
function drawTrail(
  ctx: CanvasRenderingContext2D,
  paths: readonly PathRun[],
  colors: Record<string, string> = TRAIL_COLORS,
  outline: string | null = "#0b1020",
): void {
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const trace = (p: PathRun): void => {
    ctx.beginPath();
    p.points.forEach((pt, i) => (i ? ctx.lineTo(pt.x, pt.y) : ctx.moveTo(pt.x, pt.y)));
    const only = p.points[0];
    if (p.points.length === 1 && only) ctx.lineTo(only.x + 1, only.y);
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
    ctx.strokeStyle = colors[p.status] ?? colors.free ?? "#9ca3af";
    trace(p);
    ctx.stroke();
  }
}

/**
 * Draw the roll to a 2D context. `colors` are CSS strings. Optional scoring overlays: `grades` (one grade per
 * note, as scorer.grades(t) returns) recolours notes, and `singer` ({ midi }) draws the sung pitch at the playhead.
 */
export function drawRoll(
  ctx: CanvasRenderingContext2D,
  notes: readonly Note[],
  t: number,
  { width, height, colors = {}, range, grades, singer, trail, others = [], ghost, scene, ...opts }: RollOptions,
): void {
  const c: RollColors = { bg: "#111827", grid: "#1f2937", note: "#818cf8", active: "#f472b6", playhead: "#fbbf24", text: "#6b7280", singer: "#f9fafb", other: "#22d3ee", ...colors };
  const { lo, hi } = range ?? pitchRange(notes);
  const geom = { width, height, lo, hi, ...opts };
  ctx.fillStyle = c.bg;
  ctx.fillRect(0, 0, width, height);
  if (scene) drawBackdrop(ctx, scene.layers, t, { width, pxPerSec: opts.pxPerSec ?? DEFAULTS.pxPerSec, still: scene.still });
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
  // one pass with each note's index (its grade's place), not a search for every note on screen
  const visible = onScreen(t, width, opts);
  notes.forEach((n, i) => {
    if (!visible(n)) return;
    const r = noteRect(n, t, geom);
    const grade = grades?.[i];
    ctx.fillStyle = grade && grade !== "pending" ? GRADE_COLORS[grade] : n.start <= t && t < noteEnd(n) ? c.active : c.note;
    ctx.fillRect(r.x, r.y, r.w, r.h);
  });
  if (ghost) drawTrail(ctx, ghost, GHOST_COLORS, null);
  for (const other of others) drawTrail(ctx, other.trail, { free: c.other }); // one colour, whatever the grade
  if (trail) drawTrail(ctx, trail);
  const px = width * (opts.playheadFrac ?? DEFAULTS.playheadFrac);
  ctx.fillStyle = c.playhead;
  ctx.fillRect(px - 1, 0, 2, height);
  const dot = (midi: number | null | undefined, color: string): void => {
    if (midi === null || midi === undefined || !Number.isFinite(midi)) return;
    const y = height - (midi - lo + 0.5) * rowH; // fractional pitch: the dot slides between rows
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(px, Math.max(4, Math.min(height - 4, y)), 5, 0, 2 * Math.PI);
    ctx.fill();
  };
  for (const other of others) dot(other.midi, c.other);
  dot(singer?.midi, c.singer); // last, on top
}
