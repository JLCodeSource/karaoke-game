// The viewer page's tests: the element ids watch.html declares, and the page opened at a link against a fake API.
import { installPage, setGlobal, settle, type FakeElement, type FakePage } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

export const WATCH_IDS: readonly string[] = ["player", "when", "message"];
export const TOKEN = "Abc_-0123456789abcdefghijklmnopqrstuvwxyzAB"; // invented: the shape secrets.token_urlsafe(32) makes

export interface OpenedViewer {
  page: FakePage;
  sent: string[];
}

/** Open watch.html at `hash` (the link's fragment); the server answers the share lookup with `status` and `body`. */
export async function openViewer(hash: string, status = 200, body: unknown = { kind: "video", content_type: "video/webm", created_at: 1_700_000_000 }): Promise<OpenedViewer> {
  const opened: OpenedViewer = { page: installPage(WATCH_IDS), sent: [] };
  setGlobal("location", { hash, search: "", href: `https://game.test/watch.html${hash}` });
  setGlobal("fetch", async (url: string, init?: RequestInit) => {
    opened.sent.push(`${init?.method ?? "GET"} ${url}`);
    return reply(body, { status });
  });
  await import("../js/watch-page.js");
  await settle(5);
  return opened;
}

/** The page's player: its <video> or <audio>. */
export const mediaIn = (el: FakeElement): FakeElement | null => el.querySelector("video") ?? el.querySelector("audio");
