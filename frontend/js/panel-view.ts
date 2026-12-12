// The page's side of a movable panel: where the area and the panel are, and how a place is put on the panel.
import type { PanelView } from "./panel-drag.js";

/** The part of an element this needs. */
export interface ViewElement {
  getBoundingClientRect(): { left: number; top: number; width: number; height: number };
  style: Pick<CSSStyleDeclaration, "left" | "top" | "width">;
  classList: Pick<DOMTokenList, "add" | "remove">;
}

/** The panel `box` moves in `area` (a positioned element); its place is `left`, `top` and `width` in percent of the area. */
export function elementPanelView(box: ViewElement, area: ViewElement): PanelView {
  return {
    area: () => {
      const { left, top, width, height } = area.getBoundingClientRect();
      return { left, top, width, height };
    },
    place() {
      const a = area.getBoundingClientRect();
      const b = box.getBoundingClientRect();
      return { x: ((b.left - a.left) / a.width) * 100, y: ((b.top - a.top) / a.height) * 100, w: (b.width / a.width) * 100 };
    },
    show(panel) {
      box.style.left = panel ? `${panel.x}%` : "";
      box.style.top = panel ? `${panel.y}%` : "";
      box.style.width = panel ? `${panel.w}%` : "";
      if (panel) box.classList.add("placed");
      else box.classList.remove("placed");
    },
  };
}
