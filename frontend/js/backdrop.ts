// Parallax scenes behind the piano roll: a few original, procedural scenes made of plain rectangles in layers. Each
// layer scrolls left with the song, slower than the notes (far layers slowest), and wraps round. A frame is only rect
// fills on the roll's own canvas, which the roll repaints anyway, so a scene adds no repaint area.

export type SceneId = "none" | "hills" | "skyline" | "stars";

export const SCENES: readonly { id: SceneId; label: string }[] = [
  { id: "none", label: "Plain" },
  { id: "hills", label: "Rolling hills" },
  { id: "skyline", label: "City at night" },
  { id: "stars", label: "Starfield" },
];

/** A rectangle of a layer, in the layer's own tile: one stage wide, repeated. */
export interface Block {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Layer {
  /** How fast the layer moves, as a fraction of the notes' speed. */
  speed: number;
  color: string;
  blocks: Block[];
}

export interface FillContext {
  fillStyle: string | CanvasGradient | CanvasPattern;
  fillRect(x: number, y: number, w: number, h: number): void;
}

/** Dim colours close to the roll's background, so the notes stay easy to read on top. */
const FAR = "#141a33";
const NEAR = "#1c2444";
const STAR_FAR = "#2a3260";
const STAR_NEAR = "#3a4478";

/** The design tokens (tokens.css) each kind of scene mark is painted in. */
export const SCENE_TOKENS: Readonly<Record<string, string>> = {};

export type SceneColors = Record<string, string>;

/** The scene's colours, read from the page's tokens (stub). */
export function sceneColors(_read: (token: string) => string): SceneColors {
  return {};
}

/** A small seeded random generator (mulberry32), so a scene comes out the same every time. */
function seeded(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Columns standing on the bottom edge, `step` wide, as tall as `heightAt` says. */
function columns(width: number, height: number, step: number, heightAt: (x: number) => number): Block[] {
  const blocks: Block[] = [];
  for (let x = 0; x < width; x += step) {
    const h = Math.max(1, Math.min(height, Math.round(heightAt(x))));
    blocks.push({ x, y: height - h, w: step, h });
  }
  return blocks;
}

/** A range to draw from: [least, most]. */
type Span = readonly [number, number];
const pick = (random: () => number, [least, most]: Span): number => least + random() * (most - least);

/** Towers standing side by side on the bottom edge: widths in pixels, heights as fractions of the stage. */
function towers(width: number, height: number, random: () => number, widths: Span, heights: Span): Block[] {
  const blocks: Block[] = [];
  for (let x = 0; x < width; ) {
    const w = Math.round(pick(random, widths));
    const h = Math.round(height * pick(random, heights));
    blocks.push({ x, y: height - h, w, h });
    x += w + Math.round(pick(random, [0, 8]));
  }
  return blocks;
}

/** Square stars scattered over the upper part of the stage. */
function stars(width: number, height: number, random: () => number, count: number, side: number): Block[] {
  return Array.from({ length: count }, () => ({
    x: Math.floor(random() * width),
    y: Math.floor(random() * (height * 0.8 - side)),
    w: side,
    h: side,
  }));
}

/** The layers of a scene for a stage of this size, far (slowest) first. */
export function sceneLayers(id: SceneId, width: number, height: number, _colors?: SceneColors): Layer[] {
  switch (id) {
    case "hills": {
      const wave = (x: number, scale: number, phase: number): number => scale * height * (0.5 + 0.25 * Math.sin((2 * Math.PI * x) / width + phase) + 0.15 * Math.sin((6 * Math.PI * x) / width));
      return [
        { speed: 0.1, color: FAR, blocks: columns(width, height, 16, (x) => wave(x, 0.6, 0)) },
        { speed: 0.3, color: NEAR, blocks: columns(width, height, 24, (x) => wave(x, 0.35, 2)) },
      ];
    }
    case "skyline": {
      const random = seeded(7);
      return [
        { speed: 0.12, color: FAR, blocks: towers(width, height, random, [30, 70], [0.3, 0.6]) },
        { speed: 0.35, color: NEAR, blocks: towers(width, height, random, [50, 110], [0.15, 0.35]) },
      ];
    }
    case "stars": {
      const random = seeded(11);
      return [
        { speed: 0.05, color: STAR_FAR, blocks: stars(width, height, random, 40, 2) },
        { speed: 0.2, color: STAR_NEAR, blocks: stars(width, height, random, 25, 3) },
      ];
    }
    default:
      return [];
  }
}

/** Paint the layers at song time `t`: each moved left by its share of the notes' travel, wrapping round the stage. */
export function drawBackdrop(ctx: FillContext, layers: readonly Layer[], t: number, { width, pxPerSec, still }: { width: number; pxPerSec: number; still: boolean }): void {
  for (const layer of layers) {
    let offset = still ? 0 : (layer.speed * pxPerSec * t) % width;
    if (offset < 0) offset += width; // before the song starts
    ctx.fillStyle = layer.color;
    for (const b of layer.blocks) {
      for (const shift of [-width, 0, width]) {
        const x = b.x - offset + shift;
        if (x < width && x + b.w > 0) ctx.fillRect(x, b.y, b.w, b.h);
      }
    }
  }
}
