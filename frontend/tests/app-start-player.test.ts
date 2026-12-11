// The party screen starts a player for each turn in its own page: the player reports and takes controls through that page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installSongPlayer, songPayload } from "./player-page.ts";

const player = installSongPlayer("?mode=party");
const asked: string[] = [];
setGlobal("fetch", fetchStub((url) => (asked.push(url), url === "/songs/s1" ? reply(songPayload()) : reply({}, { status: 404 }))));
const reports: unknown[] = [];
const host = { postMessage: (message: unknown) => reports.push(message) };
const hooks = (globalThis as unknown as { window: Record<string, unknown> }).window; // what the player offers: on its own window
const { startPlayer, stopPlayer } = await import("../js/app.js");
await settle();

test("startPlayer starts the song of the address it is given, as a TV player of that page", async () => {
  assert.deepEqual(asked.filter((url) => url.startsWith("/songs")), [], "the party screen's own address starts nothing");
  await startPlayer("?id=s1&tv=1", host);
  await settle();
  assert.deepEqual(asked.filter((url) => url.startsWith("/songs")), ["/songs/s1"]);
  assert.equal(typeof hooks["karaokeControl"], "function", "the page can work the player's controls");
  assert.equal(typeof hooks["karaokeBacking"], "function", "and ask for its sound");
  assert.ok(player.page.document.body.classList.contains("tv"));
});

test("a second song in the same page takes the place of the first", async () => {
  await stopPlayer();
  await startPlayer("?id=s1&tv=1", host);
  await settle();
  assert.equal(player.windowHandlers["keydown"]?.length, 1, "one set of listeners, not two");
  assert.equal(typeof hooks["karaokeControl"], "function");
});
