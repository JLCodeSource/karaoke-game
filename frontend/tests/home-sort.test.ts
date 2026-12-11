import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { installHomePage } from "./fake-home.ts";
import { reply } from "./helpers.ts";

const page = installHomePage();
for (const id of ["has-lyrics", "has-pitch", "select-all"]) page.el(id).checked = false; // a real checkbox starts unticked; the fake's starts ticked
const song = (song_id: string, title: string, artist: string) => ({ song_id, title, artist, status: "completed", has_lyrics: true });
// the server's own order: newest first
const songs = [song("s1", "Mango", "Cleo"), song("s2", "éclair", "Abe"), song("s3", "Zebra", "Bea")];
setGlobal("fetch", async (url: string) => {
  if (url.startsWith("/api/v1/songs")) return reply(songs);
  if (url.startsWith("/api/v1/music/files")) return reply({ configured: true, total: 0, files: [] });
  return reply({}, { status: 401 });
});

await import("../js/home-page.js");
await settle(5);

const titles = () => page.el("library-rows").children.map((r) => r.children[1]?.children[0]?.textContent);
const sortBy = async (order: string) => {
  page.el("library-sort").value = order;
  await page.el("library-sort").fire("change");
  await settle(2);
};

test("the library lists the newest songs first until another order is chosen, then by title or by artist", async () => {
  assert.deepEqual(titles(), ["Cleo - Mango", "Abe - éclair", "Bea - Zebra"]);
  await sortBy("title");
  assert.deepEqual(titles(), ["Abe - éclair", "Cleo - Mango", "Bea - Zebra"]);
  await sortBy("artist");
  assert.deepEqual(titles(), ["Abe - éclair", "Bea - Zebra", "Cleo - Mango"]);
  await sortBy("newest");
  assert.deepEqual(titles(), ["Cleo - Mango", "Abe - éclair", "Bea - Zebra"]);
});
