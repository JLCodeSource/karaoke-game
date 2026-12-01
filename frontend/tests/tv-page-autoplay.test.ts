// The TV page in a browser that lets pages start sound by itself (Chrome's autoplay policy says "allowed"): no press
// is asked for, and with no ?results the final score stays up for the default time.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { RESULTS_MS } from "../js/tv.js";

const ids = ["tv-root", "tv-frame", "tv-idle", "tv-who", "tv-song", "tv-score-box", "tv-score-label", "tv-score", "tv-upnext", "tv-more", "tv-remote-link", "tv-problem", "tv-start-box", "tv-start"];
const page = installPage(ids, { "tv-frame": "iframe", "tv-upnext": "ol", "tv-start": "button" });
for (const id of ["tv-frame", "tv-score-box", "tv-start-box", "tv-problem", "tv-more"]) page.el(id).hidden = true;
const timers = manualTimers();
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [{ entry_id: "a", song_id: "s-a", title: "Song a", artist: null, singers: [], status: "singing" }] });
    return reply({}, { status: 500 }); // no phone rooms: the remote's link falls back to this page's own address
  }),
);
setGlobal("EventSource", class { addEventListener(): void {} close(): void {} });
const windowHandlers: Record<string, ((event: unknown) => void)[]> = {};
setGlobal("window", { addEventListener: (type: string, fn: (event: unknown) => void) => void (windowHandlers[type] ??= []).push(fn) });
setGlobal("location", { search: "", origin: "http://tv.test" });
setGlobal("navigator", { getAutoplayPolicy: (type: string) => (type === "mediaelement" ? "allowed" : "disallowed") });
await import("../js/tv-page.js");
await settle();

test("the song starts at once, with no press and no overlay", () => {
  assert.equal(page.el("tv-start-box").hidden, true);
  assert.equal(page.el("tv-frame").src, "player.html?id=s-a&queue=1&tv=1");
  assert.equal(page.el("tv-frame").hidden, false);
});

test("the remote's link falls back to this page's own address", () => {
  assert.equal(page.el("tv-remote-link").textContent, "http://tv.test/remote.html");
});

test("the final score stays up for the default time", () => {
  windowHandlers["message"]?.forEach((fn) => fn({ origin: "http://tv.test", data: { source: "karaoke-player", type: "ended", score: 50 } }));
  assert.equal(timers.pending[0]?.ms, RESULTS_MS);
});
