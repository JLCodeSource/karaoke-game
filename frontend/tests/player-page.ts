// The player page (player.html) as app.ts's tests need it: every element it declares, the browser globals the page
// script reads, and a hand-driven animation-frame loop. Each test file loads app.ts once (it starts itself on import),
// so each sets its URL and fakes first, then imports the script.
import { readFileSync } from "node:fs";
import { FakeElement, FakeOption, installDeclaredPage, setGlobal, type FakePage } from "./fake-dom.ts";
import { fetchStub, memoryStorage, reply, roomReply } from "./helpers.ts";
import { installAudio } from "./fake-audio.ts";
import { FakePc, FakeSocket } from "./fake-rtc.ts";

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");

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
  location: { search: string; href: string; origin: string };
}

/** Install the page and the browser globals; `search` is the URL's query ("?mock=1"). */
export function installPlayer(search: string): PlayerPage {
  const page = installDeclaredPage(html);
  const { ctx, calls } = recordingContext();
  page.el("roll").context = ctx;
  page.el("guide-audio").paused = true;
  const local = memoryStorage();
  const session = memoryStorage();
  const windowHandlers: Record<string, (() => void)[]> = {};
  const frames: (() => void)[] = [];
  const location = { search, href: `https://game.test:8443/player.html${search}`, origin: "https://game.test:8443" };
  setGlobal("location", location);
  setGlobal("localStorage", local);
  setGlobal("sessionStorage", session);
  setGlobal("window", {
    devicePixelRatio: 2,
    addEventListener: (type: string, handler: () => void) => void (windowHandlers[type] ??= []).push(handler),
    removeEventListener: (type: string, handler: () => void) => void (windowHandlers[type] = (windowHandlers[type] ?? []).filter((h) => h !== handler)),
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

/**
 * The player with song s1 to load (any other request is a 404), inside a parent page it can post to, on a browser
 * with no devices, that asks for reduced motion only when told to.
 */
export function installSongPlayer(search: string, { reducedMotion = false }: { reducedMotion?: boolean } = {}): PlayerPage {
  const player = installPlayer(search);
  const window = { ...(globalThis as unknown as { window: object }).window, matchMedia: () => ({ matches: reducedMotion }), parent: { postMessage: () => {} } };
  setGlobal("window", window);
  setGlobal("navigator", {});
  serveSong(songPayload());
  return player;
}

/** Answer for song s1 with `payload`; any other request is a 404. */
export function serveSong(payload: Record<string, unknown>): void {
  setGlobal("fetch", fetchStub((url) => (url === "/songs/s1" ? reply(payload) : reply({}, { status: 404 }))));
}

/** A song as the server sends it: six short notes and three timed lines (invented). */
export function songPayload(extra: Record<string, unknown> = {}): Record<string, unknown> {
  const pitches = [60, 64, 67, 72, 62, 65];
  return {
    song_id: "s1",
    title: "Invented Song",
    artist: "Nobody",
    melody_notes: pitches.map((pitch, i) => ({ pitch, start: 1 + i, duration: 0.8 })),
    lyrics: [0, 2, 4].map((i) => ({ text: `la ${i} la`, start: 1 + i, duration: 1.8 })),
    vocal_audio_url: "minio://vocals/s1",
    lyric_offset: 0.25,
    lyrics_aligned: true,
    ...extra,
  };
}

/** setInterval/clearInterval that the test ticks by hand (`tick()` runs every live interval once). */
export function manualIntervals(): { tick(): void; live(): number } {
  const timers = new Map<number, () => void>();
  let next = 1;
  setGlobal("setInterval", (fn: () => void) => {
    timers.set(next, fn);
    return next++;
  });
  setGlobal("clearInterval", (id: number) => void timers.delete(id));
  return {
    tick: () => timers.forEach((fn) => fn()),
    live: () => timers.size,
  };
}

/**
 * Sing a whole song (notes from 1 s to 7.5 s) with the pretend singer: play, report every 0.1 s, then let it end.
 * `tick` runs the singer's intervals; `audio` is the page's audio element.
 */
export async function singThrough(audio: FakeElement, tick: () => void): Promise<void> {
  await audio.fire("play");
  for (let t = 1; t < 7.5; t += 0.1) {
    audio.currentTime = t;
    tick();
  }
  audio.currentTime = 7.5;
  tick();
  await audio.fire("ended");
}

/**
 * The player as the TV frames it (`?tv=1`) with song s1 and the night's phone room, Web Audio and WebRTC faked. Import
 * app.js after this, then settle.
 */
export function installTvPlayer(): PlayerPage {
  const player = installPlayer("?id=s1&tv=1&singer=Ann");
  setGlobal("window", { ...(globalThis as unknown as { window: object }).window, parent: { postMessage() {} } });
  installAudio(null);
  setGlobal("WebSocket", FakeSocket);
  setGlobal("RTCPeerConnection", FakePc);
  setGlobal("MediaStream", class {});
  setGlobal(
    "fetch",
    fetchStub((url) => {
      if (url === "/songs/s1") return reply(songPayload());
      if (url === "/api/v1/phone/rooms") return roomReply();
      return reply({}, { status: 404 });
    }),
  );
  return player;
}

