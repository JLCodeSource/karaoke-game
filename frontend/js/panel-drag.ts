// A panel the viewer can move and resize: drag it, drag its corner, or use the arrow keys while it has focus.
import { type Panel, type PanelStore } from "./panel-layout.js";

/** The part of an element this needs: events, and focus. */
export interface PanelElement {
  addEventListener(type: string, handler: (event: never) => void): void;
}

/** What the page gives: where the area is (pixels), where the panel is now (percent of it), and how to place the panel. */
export interface PanelView {
  area(): { left: number; top: number; width: number; height: number };
  place(): Panel;
  show(panel: Panel | null): void;
}

export interface MovablePanelOptions {
  box: PanelElement;
  grip: PanelElement;
  store: PanelStore;
  view: PanelView;
  /** The panel's height over its width. */
  shape: number;
}

export function movablePanel(_options: MovablePanelOptions): { reset(): void } {
  return { reset() {} };
}
