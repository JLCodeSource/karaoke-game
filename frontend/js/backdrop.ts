// Parallax scenes behind the piano roll (stub).

export type SceneId = "none" | "hills" | "skyline" | "stars";

export const SCENES: readonly { id: SceneId; label: string }[] = [];

export interface Block {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Layer {
  speed: number;
  color: string;
  blocks: Block[];
}

export interface FillContext {
  fillStyle: string | CanvasGradient | CanvasPattern;
  fillRect(x: number, y: number, w: number, h: number): void;
}

export function sceneLayers(_id: SceneId, _width: number, _height: number): Layer[] {
  return [];
}

export function drawBackdrop(_ctx: FillContext, _layers: readonly Layer[], _t: number, _view: { width: number; pxPerSec: number; still: boolean }): void {}
