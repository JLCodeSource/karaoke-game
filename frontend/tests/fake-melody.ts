// Shared fakes for the melody page's tests: the page's elements, a recording 2D canvas context, and a server.
import { installPage, setGlobal, type FakePage } from "./fake-dom.ts";
import { memoryStorage } from "./helpers.ts";

export const MELODY_IDS = ["roll", "title", "back", "compare", "lyrics", "api-key", "vocal", "position", "status", "where", "listen", "down", "up", "delete", "undo", "save", "next-suspect", "revert"];

/** A 2D context that records the rectangles, outlines (by colour), line dashes and text it was asked to draw, and keeps any property set on it. */
export function recordingContext(): Record<string, unknown> & { rects: unknown[][]; texts: string[]; strokes: number; outlines: unknown[]; dashes: unknown[] } {
  const log = { rects: [] as unknown[][], texts: [] as string[], strokes: 0, outlines: [] as unknown[], dashes: [] as unknown[] };
  const props: Record<string, unknown> = {};
  return new Proxy(props, {
    get(_, name: string) {
      if (name in log) return log[name as keyof typeof log];
      if (name === "fillRect") return (...a: unknown[]) => log.rects.push([props.fillStyle, ...a]);
      if (name === "strokeRect") return () => void (log.strokes++, log.outlines.push(props.strokeStyle));
      if (name === "setLineDash") return (dash: number[]) => void log.dashes.push(dash);
      if (name === "fillText") return (text: string) => log.texts.push(text);
      if (name in props) return props[name];
      return () => {};
    },
    set(_, name: string, value: unknown) {
      props[name] = value;
      return true;
    },
  }) as never;
}

export interface MelodyWorld {
  page: FakePage;
  ctx: ReturnType<typeof recordingContext>;
  frames: (() => void)[];
  resize: (() => void)[];
  storage: ReturnType<typeof memoryStorage>;
}

/** Install the globals the melody page reads at load time. */
export function melodyWorld({ search = "?id=song%201", dpr = 2 as number | undefined, context = true } = {}): MelodyWorld {
  const page = installPage(MELODY_IDS, { roll: "canvas", vocal: "audio", position: "input", "api-key": "input" });
  const ctx = recordingContext();
  if (context) page.el("roll").context = ctx;
  const frames: (() => void)[] = [];
  const resize: (() => void)[] = [];
  const storage = memoryStorage();
  setGlobal("location", { search });
  setGlobal("sessionStorage", storage);
  setGlobal("window", { devicePixelRatio: dpr, addEventListener: (_: string, fn: () => void) => void resize.push(fn) });
  setGlobal("requestAnimationFrame", (fn: () => void) => void frames.push(fn));
  return { page, ctx, frames, resize, storage };
}
