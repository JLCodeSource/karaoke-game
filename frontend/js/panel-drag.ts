// A panel the viewer can move and resize: drag it, drag its corner, or use the arrow keys while it has focus.
import { movePanel, panelKey, resizePanel, type Panel, type PanelStore } from "./panel-layout.js";

/** The part of an element this needs: events, and focus. */
export interface PanelElement extends EventTarget {
  /** Where the panel says `data-panels-ready`. */
  dataset: DOMStringMap | Record<string, string>;
  /** Keep the pointer's events coming to this element while it is down (where the browser has it). */
  setPointerCapture?(pointerId: number): void;
}

/** The parts of a pointer or key event this reads. */
interface PanelEvent {
  clientX: number;
  clientY: number;
  pointerId: number;
  key: string;
  shiftKey: boolean;
  preventDefault(): void;
  stopPropagation(): void;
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

/** Make the panel movable; a place kept in `store` is shown at once. `reset` puts it back where the page's style had it. */
export function movablePanel({ box, grip, store, view, shape }: MovablePanelOptions): { reset(): void } {
  const ratio = (): number => {
    const { width, height } = view.area();
    return shape * (width / height);
  };
  let drag: { how: "move" | "resize"; from: Panel; x: number; y: number } | null = null;
  const on = (element: PanelElement, type: string, handler: (event: PanelEvent) => void): void => element.addEventListener(type, handler as unknown as EventListener);
  const begin = (element: PanelElement, how: "move" | "resize") =>
    on(element, "pointerdown", (event) => {
      event.preventDefault();
      event.stopPropagation(); // the corner is inside the panel: only the corner's drag starts
      element.setPointerCapture?.(event.pointerId);
      drag = { how, from: view.place(), x: event.clientX, y: event.clientY };
    });
  begin(box, "move");
  begin(grip, "resize");
  const follow = (event: PanelEvent): void => {
    if (!drag) return;
    const { width, height } = view.area();
    const dx = ((event.clientX - drag.x) / width) * 100;
    const dy = ((event.clientY - drag.y) / height) * 100;
    view.show(drag.how === "move" ? movePanel(drag.from, dx, dy, ratio()) : resizePanel(drag.from, dx, ratio()));
  };
  const finish = (): void => {
    if (!drag) return;
    drag = null;
    store.write(view.place());
  };
  for (const element of [box, grip]) {
    on(element, "pointermove", follow);
    on(element, "pointerup", finish);
    on(element, "pointercancel", finish);
  }
  on(box, "keydown", (event) => {
    const moved = panelKey(view.place(), event.key, event.shiftKey, ratio());
    if (!moved) return;
    event.preventDefault();
    event.stopPropagation(); // the page's own arrow keys (jump in the song) are not for a focused panel
    view.show(moved);
    store.write(moved);
  });
  const saved = store.read();
  if (saved) view.show(saved);
  box.dataset["panelsReady"] = "true"; // the handlers are on: a drag works from here
  return {
    reset() {
      store.write(null);
      view.show(null);
    },
  };
}
