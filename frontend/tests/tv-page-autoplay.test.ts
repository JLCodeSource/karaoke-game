// The TV page in a browser that lets pages start sound by itself (Chrome's autoplay policy says "allowed"): no press
// is asked for, and with no ?results the final score stays up for the default time.
import { usePlayer } from "../js/party-player.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installQuietEvents, installTvPage } from "./tv-page-fake.ts";
import { RESULTS_MS } from "../js/tv.js";

const page = installTvPage();
const started: string[] = [];
usePlayer({ start: async (search) => void started.push(search), stop: async () => {} });
const timers = manualTimers();
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [{ entry_id: "a", song_id: "s-a", title: "Song a", artist: null, singers: [], status: "singing" }] });
    return reply({}, { status: 500 }); // no remote link route: the remote's link falls back to this page's own address
  }),
);
installQuietEvents();
const windowHandlers: Record<string, ((event: unknown) => void)[]> = {};
setGlobal("window", { addEventListener: (type: string, fn: (event: unknown) => void) => void (windowHandlers[type] ??= []).push(fn) });
setGlobal("location", { search: "?handover=0", origin: "http://tv.test" });
setGlobal("navigator", { getAutoplayPolicy: (type: string) => (type === "mediaelement" ? "allowed" : "disallowed") });
await import("../js/tv-page.js");
await settle();

test("the song starts at once, with no press and no overlay", () => {
  assert.equal(page.el("tv-start-box").hidden, true);
  assert.deepEqual(started, ["?id=s-a&queue=1&tv=1"]);
  assert.equal(page.el("tv-stage").hidden, false);
});

test("the remote's link falls back to this page's own address, with the https note and no QR code", () => {
  assert.equal(page.el("tv-remote-link").textContent, "http://tv.test/remote.html");
  assert.deepEqual(page.el("tv-qr").nodes, []);
  assert.equal(page.el("tv-remote-note").hidden, false);
});

test("the final score stays up for the default time", () => {
  windowHandlers["message"]?.forEach((fn) => fn({ origin: "http://tv.test", data: { source: "karaoke-player", type: "ended", score: 50 } }));
  assert.equal(timers.pending[0]?.ms, RESULTS_MS);
});
