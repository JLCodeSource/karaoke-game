// The player shows the cover art a song came with (an import from the music folder), and nothing for a song without.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const { page } = installPlayer("");
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/with") return reply(songPayload({ cover_url: "/api/v1/songs/with/cover" }));
    if (url === "/songs/without") return reply(songPayload());
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

const open = async (id: string) => {
  page.el("song-id").value = id;
  await page.el("song-form").fire("submit");
  await settle();
};

test("a song with cover art shows it beside the title", async () => {
  await open("with");
  assert.equal(page.el("cover").src, "/api/v1/songs/with/cover");
  assert.equal(page.el("cover").hidden, false);
  assert.equal(page.el("cover").alt, "", "decoration: the title already names the song");
});

test("a song without cover art shows none, even after one that had it", async () => {
  await open("without");
  assert.equal(page.el("cover").hidden, true);
  assert.equal(page.el("cover").src, "");
});
