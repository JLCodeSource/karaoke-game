// The listening lab opened for one song (lab.html?id=...), as the player and the notes page link it
// (karaoke-frontend.13): that song is chosen at once, and the lab links back to singing it and to its notes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeOption, installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

const page = installPage(["song", "start", "duration", "stem", "score", "save", "status", "excerpt", "choices", "rate", "audio", "song-links", "sing-link", "notes-link"], {
  song: "select",
  audio: "audio",
});
page.el("song-links").hidden = true; // as in the markup
setGlobal("Option", FakeOption);
setGlobal("location", { search: "?id=s%202" });
setGlobal("fetch", async (url: string) => {
  if (url.startsWith("/api/v1/songs?")) return reply([{ song_id: "s 2", title: "Invented", artist: "Nobody", status: "completed" }]);
  if (url.endsWith("/stems")) return reply({ active: "high", options: ["fast", "high"] });
  throw new Error(`unexpected ${url}`);
});
await import("../js/lab-page.js");
await settle(5);

test("the song in the address is chosen, ready to compare", () => {
  assert.equal(page.el("song").value, "s 2");
  assert.equal(page.el("choices").children.length, 2);
});

test("the lab links to singing the song and to its notes", () => {
  assert.equal(page.el("song-links").hidden, false);
  assert.equal(page.el("sing-link").href, "player.html?id=s%202");
  assert.equal(page.el("notes-link").href, "melody.html?id=s%202");
});
