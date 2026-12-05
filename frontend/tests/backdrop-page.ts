// The player page set up for the parallax-scene tests: a song, a saved scene choice, and a roll canvas that records
// each rect it fills with the colour it was filled in. Each test file calls `backdropPage`, then imports app.ts.
import { setGlobal } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, songPayload, type PlayerPage } from "./player-page.ts";

export interface BackdropPage {
  player: PlayerPage;
  /** Every rect filled on the roll, oldest first: its colour and [x, y, w, h]. */
  roll: { color: string; rect: number[] }[];
  /** The x of each rect filled in `color` since the last `roll.length = 0`. */
  xs(color: string): number[];
}

/** `tokens`: custom properties the page's styles give (getComputedStyle); without it, the page has no styles to read. */
export function backdropPage(search: string, { saved, reducedMotion = false, tokens }: { saved?: string; reducedMotion?: boolean; tokens?: Record<string, string> } = {}): BackdropPage {
  const player = installPlayer(search);
  if (saved !== undefined) player.local.setItem("karaoke.backdrop", saved);
  const roll: { color: string; rect: number[] }[] = [];
  let color = "";
  player.page.el("roll").context = new Proxy(
    {},
    {
      get: (_target, name) => {
        if (name === "fillRect") return (...rect: number[]) => void roll.push({ color, rect });
        if (name === "measureText") return () => ({ width: 0 });
        return () => {};
      },
      set: (_target, name, value) => {
        if (name === "fillStyle") color = String(value);
        return true;
      },
    },
  );
  const window = { ...(globalThis as unknown as { window: object }).window, matchMedia: () => ({ matches: reducedMotion }), parent: { postMessage: () => {} } };
  setGlobal("window", window);
  setGlobal("navigator", {});
  if (tokens) setGlobal("getComputedStyle", () => ({ getPropertyValue: (name: string) => tokens[name] ?? "" }));
  setGlobal("fetch", fetchStub((url) => (url === "/songs/s1" ? reply(songPayload()) : reply({}, { status: 404 }))));
  return { player, roll, xs: (wanted) => roll.filter((r) => r.color === wanted).map((r) => r.rect[0]!) };
}
