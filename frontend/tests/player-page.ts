// The player page (player.html) as app.ts's tests need it: every element it declares, the browser globals the page
// script reads, and a hand-driven animation-frame loop. Each test file loads app.ts once (it starts itself on import),
// so each sets its URL and fakes first, then imports the script.
import { readFileSync } from "node:fs";
import { FakeElement, FakeOption, installPage, setGlobal, type FakePage } from "./fake-dom.ts";
import { memoryStorage } from "./helpers.ts";

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");

/** Every element id in player.html, with its tag. */
function declared(): { tags: Record<string, string>; hidden: string[]; disabled: string[] } {
  const tags: Record<string, string> = {};
  const hidden: string[] = [];
  const disabled: string[] = [];
  for (const [open, tag, id] of html.matchAll(/<([a-z0-9]+)\b[^>]*\bid="([^"]+)"[^>]*>/g)) {
    if (!tag || !id) continue;
    tags[id] = tag;
    if (/\shidden[\s>]/.test(open)) hidden.push(id);
    if (/\sdisabled[\s>]/.test(open)) disabled.push(id);
  }
  return { tags, hidden, disabled };
}

/** A canvas context that accepts any drawing call and records the names. */
export function recordingContext(): { ctx: object; calls: string[] } {
  const calls: string[] = [];
  const ctx: object = new Proxy(
    {},
    {
      get: (_target, name) => (...args: unknown[]) => {
        calls.push(String(name));
        return name === "measureText" ? { width: args.length } : undefined;
      },
      set: () => true,
    },
  );
  return { ctx, calls };
}

export interface PlayerPage {
  page: FakePage;
  local: ReturnType<typeof memoryStorage>;
  session: ReturnType<typeof memoryStorage>;
  /** What the page's `window` was asked to listen for. */
  windowHandlers: Record<string, (() => void)[]>;
  /** Animation frames the page asked for and has not been given yet. */
  frames: (() => void)[];
  /** Give every waiting animation frame its turn. */
  frame(): void;
  canvasCalls: string[];
  location: { search: string; href: string };
}

/** Install the page and the browser globals; `search` is the URL's query ("?mock=1"). */
export function installPlayer(search: string): PlayerPage {
  const { tags, hidden, disabled } = declared();
  const page = installPage(Object.keys(tags), tags);
  for (const id of hidden) page.el(id).hidden = true;
  for (const id of disabled) page.el(id).disabled = true;
  const { ctx, calls } = recordingContext();
  page.el("roll").context = ctx;
  page.el("guide-audio").paused = true;
  const local = memoryStorage();
  const session = memoryStorage();
  const windowHandlers: Record<string, (() => void)[]> = {};
  const frames: (() => void)[] = [];
  const location = { search, href: `http://game.test/player.html${search}` };
  setGlobal("location", location);
  setGlobal("localStorage", local);
  setGlobal("sessionStorage", session);
  setGlobal("window", {
    devicePixelRatio: 2,
    addEventListener: (type: string, handler: () => void) => void (windowHandlers[type] ??= []).push(handler),
  });
  setGlobal("Option", FakeOption);
  setGlobal("requestAnimationFrame", (fn: () => void) => frames.push(fn));
  setGlobal("cancelAnimationFrame", () => {});
  return {
    page,
    local,
    session,
    windowHandlers,
    frames,
    frame() {
      for (const fn of frames.splice(0)) fn();
    },
    canvasCalls: calls,
    location,
  };
}

export type { FakeElement };
