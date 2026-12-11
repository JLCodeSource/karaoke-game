import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { installHomePage } from "./fake-home.ts";
import { must, reply } from "./helpers.ts";

const page = installHomePage();
const timers = manualTimers(); // the library asks again every few seconds while a song is being prepared
for (const id of ["has-lyrics", "has-pitch", "select-all"]) page.el(id).checked = false; // a real checkbox starts unticked; the fake's starts ticked
const songs = [{ song_id: "s1", title: "Waiting Song", status: "processing", has_lyrics: false }];
const file = (file_id: number, title: string) => ({ file_id, path: `${file_id}.mp3`, title, lyrics: null, has_pitch: null, song_id: null });
const files = [file(1, "Gamma")];
setGlobal("fetch", async (url: string) => {
  if (url.startsWith("/api/v1/songs")) return reply(songs);
  if (url.startsWith("/api/v1/music/files")) return reply({ configured: true, total: files.length, files });
  return reply({}, { status: 401 });
});

await import("../js/home-page.js");
await settle(5);

const row = (i: number) => must(page.el("library-rows").children[i]);
const box = (i: number) => must(row(i).children[5]?.children[0]);

// A redraw that swaps the elements drops the keyboard's focus, so the Space meant to tick a song goes nowhere
test("reading the library again with nothing new leaves the rows as they are, tick and all", async () => {
  const before = box(0);
  before.checked = true;
  await before.fire("change");
  await timers.run();
  await settle(5);
  assert.equal(box(0), before, "the same checkbox, still holding the focus");
  assert.equal(before.checked, true);
});

test("when the rows do change, the ticked song stays ticked and its checkbox gets the focus back", async () => {
  Object.defineProperty(document, "activeElement", { value: box(0), configurable: true });
  files.push(file(2, "Delta"));
  await timers.run();
  await settle(5);
  assert.equal(page.el("library-rows").children.length, 2);
  assert.equal(box(0).checked, true);
  assert.equal(box(0).focused, 1);
  assert.equal(box(1).focused, 0);
});
