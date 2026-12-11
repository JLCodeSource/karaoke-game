import { readFileSync } from "node:fs";
// Shared fakes for the player's tests.
import type { KeyValueStorage } from "../js/types.js";
import type { Recording } from "../js/recordings.js";

/** A storage that keeps its values in a Map (also reachable as `data`). */
export function memoryStorage(initial: Record<string, string> = {}): KeyValueStorage & { data: Map<string, string> } {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => void data.set(key, value),
    removeItem: (key) => void data.delete(key),
    data,
  };
}

/** A storage whose methods do what the test gives them; the ones left out do nothing. */
export function storageWith(parts: Partial<KeyValueStorage>): KeyValueStorage {
  return { getItem: () => null, setItem: () => {}, removeItem: () => {}, ...parts };
}

/** A storage that refuses everything, like a browser with site data blocked. */
export const brokenStorage: KeyValueStorage = storageWith({
  getItem: () => {
    throw new Error("blocked");
  },
  setItem: () => {
    throw new Error("blocked");
  },
  removeItem: () => {
    throw new Error("blocked");
  },
});

/** The value, after checking it is there (for what the code under test may return null for). */
export function must<T>(value: T | null | undefined): T {
  if (value === null || value === undefined) throw new Error("expected a value");
  return value;
}

/** A fake media element: the bits of HTMLMediaElement the player's clock and guide code use. */
export class FakeMedia {
  currentTime = 0;
  duration = Number.NaN;
  paused = true;
  playbackRate = 1;
  volume = 1;
  plays = 0;
  listeners: Record<string, (() => void)[]> = {};
  addEventListener(name: string, fn: () => void): void {
    (this.listeners[name] ??= []).push(fn);
  }
  removeEventListener(name: string, fn: () => void): void {
    this.listeners[name] = (this.listeners[name] ?? []).filter((f) => f !== fn);
  }
  emit(name: string): void {
    for (const fn of this.listeners[name] ?? []) fn();
  }
  play(): Promise<void> {
    this.paused = false;
    this.plays++;
    return Promise.resolve();
  }
  pause(): void {
    this.paused = true;
  }
  /** This fake, as the element the code under test asks for. */
  get element(): HTMLMediaElement {
    return this as unknown as HTMLMediaElement;
  }
}

/** A fake media element that also keeps the source it is given. */
export const mediaWithSrc = (): FakeMedia & { src: string } => Object.assign(new FakeMedia(), { src: "" });

/** A fetch answer: enough of a Response for the code under test (`ok`, `status`, `json()`). */
export function reply(body: unknown = {}, { status = 200, headers = {} }: { status?: number; headers?: Record<string, string> } = {}): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body, headers: new Headers(headers) } as unknown as Response;
}

/** A fetch that asks `handler` (given the url as text) for each answer. */
export function fetchStub(handler: (url: string, init?: RequestInit) => Response | Promise<Response>): typeof fetch {
  return async (input, init) => handler(String(input), init);
}

/** What POST /api/v1/phone/rooms answers: room r1 (player token tk, phone token pt) on `origin`'s join page. */
export function roomReply({ origin = "https://game.test", qrSvg = "<svg/>" }: { origin?: string; qrSvg?: string } = {}): Response {
  return reply({ room: "r1", player_token: "tk", join_url: `${origin}/phone.html#room=r1&token=pt`, qr_svg: qrSvg });
}

/** A saved take as the server lists it, with invented details; `fields` overrides any of them. */
export function aRecording(fields: Partial<Recording> = {}): Recording {
  return { recording_id: "r1", player_id: "p1", song_id: "s1", kind: "audio", content_type: "audio/webm", size: 4, created_at: 1_700_000_000, offset_ms: 0, ...fields };
}

/** The ids in `ids` that the page's markup does not declare as `id="..."` (a page test asserts this is empty). */
export function missingIds(html: string, ids: readonly string[]): string[] {
  const declared = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]));
  return ids.filter((id) => !declared.has(id));
}

/** The rules of one of the pages' stylesheets (css/NAME.css). */
export const readCss = (name: string): string => readFileSync(new URL(`../css/${name}.css`, import.meta.url), "utf8");
