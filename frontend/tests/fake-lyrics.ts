// Shared fakes for the lyrics page's tests: its elements, and a server that records what the page sends.
import { installPage, setGlobal, type FakeElement, type FakePage } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

export const LYRICS_IDS = ["title", "status", "back", "lines", "save", "revert", "export"];

export const ORIGINAL = [
  { text: "La la lah", start: 1, duration: 2 },
  { text: "Second line", start: 3.5, duration: 2 },
];

export interface LyricsWorld {
  page: FakePage;
  /** What the page sent that was not a read: method and parsed body. */
  changes: [string, unknown][];
  /** The status the server answers a save with. */
  saveStatus: { value: number };
  /** The status the server answers a revert with. */
  revertStatus: { value: number };
}

/** The lyrics page's elements and a server holding ORIGINAL (and `edited`), for a host or not. */
export function lyricsWorld({ search = "?id=s", host = true, edited = null as unknown[] | null } = {}): LyricsWorld {
  const page = installPage(LYRICS_IDS, { back: "a", export: "a", save: "button", revert: "button" });
  const changes: [string, unknown][] = [];
  const saveStatus = { value: 200 };
  const revertStatus = { value: 204 };
  let saved = edited;
  setGlobal("location", { search });
  setGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host });
    if (url === "/songs/s") return reply({ title: "Solo", artist: "Nobody" });
    const method = init?.method ?? "GET";
    if (method === "GET") return reply({ original: ORIGINAL, edited: saved });
    changes.push([method, init?.body ? JSON.parse(String(init.body)) : null]);
    if (method === "DELETE") {
      if (revertStatus.value !== 204) return reply({}, { status: revertStatus.value });
      saved = null;
      return new Response(null, { status: 204 });
    }
    return reply({}, { status: saveStatus.value });
  });
  return { page, changes, saveStatus, revertStatus };
}

/** The page's rows of lines: each has a time input and a words input. */
export const rows = (page: FakePage): FakeElement[] => page.el("lines").children;
export const timeOf = (row: FakeElement | undefined): FakeElement => row?.querySelector(".line-start") ?? fail("no time input");
export const wordsOf = (row: FakeElement | undefined): FakeElement => row?.querySelector(".line-text") ?? fail("no words input");

function fail(message: string): never {
  throw new Error(message);
}
