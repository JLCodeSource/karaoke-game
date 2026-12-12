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

/** `ratio` is a panel's height as a share of the area's height, per percent of width: (height / width) * (area width / area height). */
export function snapPanel(_panel: Panel, _ratio: number): Panel {
  return { x: 0, y: 0, w: 0 };
}

/** Move by (dx, dy) percent, snapped and kept inside the margins. */
export function movePanel(_panel: Panel, _dx: number, _dy: number, _ratio: number): Panel {
  return { x: 0, y: 0, w: 0 };
}

/** Make `dw` percent wider (or narrower), snapped, within limits, and still inside the margins. */
export function resizePanel(_panel: Panel, _dw: number, _ratio: number): Panel {
  return { x: 0, y: 0, w: 0 };
}

/** The panel moved by an arrow key (a step), or resized with Shift; null for any other key. */
export function panelKey(_panel: Panel, _key: string, _shift: boolean, _ratio: number): Panel | null {
  return null;
}

export interface PanelStore {
  read(): Panel | null;
  write(panel: Panel | null): void;
}

/** The panel's place kept under `key` in storage; storage that is missing, throws or holds rubbish remembers nothing. */
export function panelStore(_key: string, _storage?: { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void }): PanelStore {
  return { read: () => null, write: () => {} };
}
