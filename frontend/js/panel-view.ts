// The page's side of a movable panel: where the area and the panel are, and how a place is put on the panel.
import type { PanelView } from "./panel-drag.js";

/** The part of an element this needs. */
export interface ViewElement {
  getBoundingClientRect(): { left: number; top: number; width: number; height: number };
  style: Record<string, string>;
  classList: { add(name: string): void; remove(name: string): void };
}

export function elementPanelView(_box: ViewElement, _area: ViewElement): PanelView {
  return { area: () => ({ left: 0, top: 0, width: 1, height: 1 }), place: () => ({ x: 0, y: 0, w: 0 }), show: () => {} };
}
