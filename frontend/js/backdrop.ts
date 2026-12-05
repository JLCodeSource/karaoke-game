// Parallax scenes behind the piano roll: a few original, procedural scenes made of plain rectangles in layers. Each
// layer scrolls left with the song, slower than the notes (far layers slowest), and wraps round. A frame is only rect
// fills on the roll's own canvas, which the roll repaints anyway, so a scene adds no repaint area.

import type { KeyValueStorage } from "./types.js";

export type SceneId = "none" | "hills" | "skyline" | "stars";

export const SCENES: readonly { id: SceneId; label: string }[] = [
  { id: "none", label: "Plain" },
  { id: "hills", label: "Rolling hills" },
  { id: "skyline", label: "City at night" },
  { id: "stars", label: "Starfield" },
];

const SCENE_KEY = "karaoke.backdrop";

/** The scene the player chose last time; the plain roll when none was chosen, storage is blocked or the scene is gone. */
export function loadScene(storage: KeyValueStorage | undefined = globalThis.localStorage): SceneId {
  let saved: string | null | undefined = null;
  try {
    saved = storage?.getItem(SCENE_KEY);
  } catch {
    // storage blocked: the plain roll
  }
  return SCENES.find((s) => s.id === saved)?.id ?? "none";
}

export function saveScene(id: string, storage: KeyValueStorage | undefined = globalThis.localStorage): void {
  try {
    storage?.setItem(SCENE_KEY, id);
  } catch {
    // storage unavailable: the choice only lasts for this page
  }
}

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

/** The design tokens (tokens.css) each kind of scene mark is painted in. */
export const SCENE_TOKENS = { far: "--scene-far", near: "--scene-near", starFar: "--scene-star-far", starNear: "--scene-star-near" } as const;

export type SceneColors = Record<keyof typeof SCENE_TOKENS, string>;

/** The tokens' dark values, for a page whose styles cannot be read: dim, close to the roll's background. */
const FALLBACK: SceneColors = { far: "#141a33", near: "#1c2444", starFar: "#2a3260", starNear: "#3a4478" };

/** The scene's colours, read from the page's tokens (`read` gives a custom property's value, "" when unset). */
export function sceneColors(read: (token: string) => string): SceneColors {
  const colors = { ...FALLBACK };
  for (const key of Object.keys(SCENE_TOKENS) as (keyof SceneColors)[]) colors[key] = read(SCENE_TOKENS[key]).trim() || FALLBACK[key];
  return colors;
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
export function sceneLayers(id: SceneId, width: number, height: number, colors: SceneColors = FALLBACK): Layer[] {
  switch (id) {
    case "hills": {
      const wave = (x: number, scale: number, phase: number): number => scale * height * (0.5 + 0.25 * Math.sin((2 * Math.PI * x) / width + phase) + 0.15 * Math.sin((6 * Math.PI * x) / width));
      return [
        { speed: 0.1, color: colors.far, blocks: columns(width, height, 16, (x) => wave(x, 0.6, 0)) },
        { speed: 0.3, color: colors.near, blocks: columns(width, height, 24, (x) => wave(x, 0.35, 2)) },
      ];
    }
    case "skyline": {
      const random = seeded(7);
      return [
        { speed: 0.12, color: colors.far, blocks: towers(width, height, random, [30, 70], [0.3, 0.6]) },
        { speed: 0.35, color: colors.near, blocks: towers(width, height, random, [50, 110], [0.15, 0.35]) },
      ];
    }
    case "stars": {
      const random = seeded(11);
      return [
        { speed: 0.05, color: colors.starFar, blocks: stars(width, height, random, 40, 2) },
        { speed: 0.2, color: colors.starNear, blocks: stars(width, height, random, 25, 3) },
      ];
    }
    default:
      return [];
  }
}

/** What drawRoll paints behind the notes (roll.ts RollOptions.scene). */
export interface Scene {
  layers: readonly Layer[];
  still: boolean;
}

/**
 * The scene to paint for a choice and stage size, or null for the plain roll. Layers are made once per scene and
 * size, so a frame costs only the rect fills; `still` is asked only when there is a scene.
 */
export function sceneMaker(colors: SceneColors): (id: SceneId, width: number, height: number, still: () => boolean) => Scene | null {
  let made: { id: SceneId; width: number; height: number; layers: Layer[] } | null = null;
  return (id, width, height, still) => {
    if (id === "none") return null;
    if (made?.id !== id || made.width !== width || made.height !== height) made = { id, width, height, layers: sceneLayers(id, width, height, colors) };
    return { layers: made.layers, still: still() };
  };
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
