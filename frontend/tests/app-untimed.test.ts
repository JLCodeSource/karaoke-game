// Characterisation: a song whose lyrics have no timestamps, found by typing its id into the form.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const { page } = installPlayer("?debug=1");
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/s1") return reply(songPayload({ lyrics: [], plain_lyrics: ["la la la", "la la"], vocal_audio_url: null, lyric_offset: undefined, lyrics_aligned: false, melody_notes: [] }));
    if (url === "/songs/nolyrics") return reply(songPayload({ lyrics: [], lyrics_status: "not_found", vocal_audio_url: null }));
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

test("the typed song id loads the song, with an untimed-lyrics note and no cue", async () => {
  page.el("song-id").value = "s1";
  await page.el("song-form").fire("submit");
  await settle();
  assert.equal(page.el("player").hidden, false);
  assert.equal(page.el("lyrics-note").hidden, false);
  assert.equal(page.el("lyrics-aligned").hidden, true);
  assert.equal(page.el("cue").hidden, true, "no countdown for untimed lyrics");
  assert.equal(page.el("cue-text").textContent, "");
  assert.equal(page.el("lyrics-offset").textContent, "0 s");
  assert.equal(page.el("status").textContent, "");
});

test("a song with no notes has no key to suggest", async () => {
  page.el("status").textContent = "";
  (globalThis.localStorage as { setItem(k: string, v: string): void }).setItem("voiceRange", JSON.stringify({ low: 50, high: 62 }));
  await page.el("key-suggest").fire("click");
  await settle();
  assert.equal(page.el("status").textContent, "");
  assert.equal(page.el("key-value").textContent, "Original key");
});
