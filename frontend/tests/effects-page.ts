// The player page set up for the hit-effect tests: a singer who hits the notes, and an effects canvas that records
// what is drawn on it. Each test file calls `effectsPage`, then imports app.ts (which starts itself on import).
import { setGlobal } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, manualIntervals, songPayload, type PlayerPage } from "./player-page.ts";

export interface EffectsPage {
  player: PlayerPage;
  /** What was drawn on the effects canvas: the width of each rect filled, and how many times it was wiped. */
  fx: { rects: number[]; clears: number };
  /** Advance the song to `end` seconds, one tenth of a second at a time, as a singing player would. */
  singUntil(end: number, from?: number): void;
}

export function effectsPage(search: string, options: { reducedMotion?: boolean } = {}): EffectsPage {
  const player = installPlayer(search);
  const singer = manualIntervals();
  const fx = { rects: [] as number[], clears: 0 };
  player.page.el("fx").context = {
    fillStyle: "",
    globalAlpha: 1,
    setTransform: () => {},
    clearRect: () => void fx.clears++,
    fillRect: (_x: number, _y: number, w: number) => void fx.rects.push(w),
  };
  const window = { ...(globalThis as unknown as { window: object }).window, matchMedia: () => ({ matches: options.reducedMotion === true }), parent: { postMessage: () => {} } };
  setGlobal("window", window);
  setGlobal("navigator", {});
  setGlobal("fetch", fetchStub((url) => (url === "/songs/s1" ? reply(songPayload()) : reply({}, { status: 404 }))));
  const audio = player.page.el("audio");
  return {
    player,
    fx,
    singUntil(end, from = 1) {
      for (let t = from; t < end; t += 0.1) {
        audio.currentTime = t;
        singer.tick();
        player.frame();
      }
    },
  };
}
