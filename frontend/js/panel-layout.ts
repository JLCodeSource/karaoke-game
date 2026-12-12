// Where a movable panel sits (the singer's video box on the TV): the maths and the memory, with no page in it.

/** A panel's place: its left, top and width as percentages of the area it moves in; its height follows its shape. */
export interface Panel {
  x: number;
  y: number;
  w: number;
}

/** The step panels snap to, in percent. */
export const GRID = 2;
/** The edge left clear all round, in percent, so nothing is lost to a TV's overscan. */
export const MARGIN = 2;
export const MIN_WIDTH = 10;
export const MAX_WIDTH = 60;

const onGrid = (value: number): number => Math.round(value / GRID) * GRID;
const clamp = (value: number, low: number, high: number): number => Math.min(Math.max(value, low), Math.max(low, high));

/** Keep `panel` whole inside the margins (and its width within its limits). `ratio` is a panel's height as a share of the
 * area's height, per percent of its width: (height / width) * (area width / area height). */
function inside(panel: Panel, ratio: number): Panel {
  const w = clamp(panel.w, MIN_WIDTH, Math.min(MAX_WIDTH, 100 - 2 * MARGIN, (100 - 2 * MARGIN) / ratio));
  return { x: clamp(panel.x, MARGIN, 100 - MARGIN - w), y: clamp(panel.y, MARGIN, 100 - MARGIN - w * ratio), w };
}

export function snapPanel(panel: Panel, ratio: number): Panel {
  return inside({ x: onGrid(panel.x), y: onGrid(panel.y), w: onGrid(panel.w) }, ratio);
}

/** Move by (dx, dy) percent, snapped and kept inside the margins. */
export function movePanel(panel: Panel, dx: number, dy: number, ratio: number): Panel {
  return snapPanel({ ...panel, x: panel.x + dx, y: panel.y + dy }, ratio);
}

/** Make `dw` percent wider (or narrower), snapped, within limits, and still inside the margins. */
export function resizePanel(panel: Panel, dw: number, ratio: number): Panel {
  const room = Math.min(100 - MARGIN - panel.x, (100 - MARGIN - panel.y) / ratio); // the widest it can be where it is
  const w = clamp(onGrid(panel.w + dw), MIN_WIDTH, Math.min(MAX_WIDTH, room));
  return inside({ ...panel, w }, ratio);
}

const ARROWS: Readonly<Record<string, readonly [number, number]>> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

/** The panel moved by an arrow key (a step), or resized with Shift (right and down widen it); null for any other key. */
export function panelKey(panel: Panel, key: string, shift: boolean, ratio: number): Panel | null {
  const arrow = ARROWS[key];
  if (!arrow) return null;
  const [x, y] = arrow;
  return shift ? resizePanel(panel, (x + y) * GRID, ratio) : movePanel(panel, x * GRID, y * GRID, ratio);
}

export interface PanelStore {
  read(): Panel | null;
  write(panel: Panel | null): void;
}

type Storage = { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void };

const isPanel = (value: unknown): value is Panel => {
  const p = value as Partial<Record<keyof Panel, unknown>> | null;
  return typeof p === "object" && p !== null && [p.x, p.y, p.w].every((n) => typeof n === "number" && Number.isFinite(n));
};

/** The panel's place kept under `key` in storage; storage that is missing, throws or holds rubbish remembers nothing. */
export function panelStore(key: string, storage: Storage | undefined = globalThis.localStorage): PanelStore {
  return {
    read() {
      try {
        const value: unknown = JSON.parse(storage?.getItem(key) ?? "null");
        return isPanel(value) ? { x: value.x, y: value.y, w: value.w } : null;
      } catch {
        return null;
      }
    },
    write(panel) {
      try {
        if (panel) storage?.setItem(key, JSON.stringify(panel));
        else storage?.removeItem(key);
      } catch {
        /* not remembered */
      }
    },
  };
}
