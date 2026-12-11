import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { installHomePage } from "./fake-home.ts";
import { must, reply } from "./helpers.ts";

const page = installHomePage();
for (const id of ["has-lyrics", "has-pitch", "select-all"]) page.el(id).checked = false; // a real checkbox starts unticked; the fake's starts ticked
const song = (song_id: string, title: string, extra: object) => ({ song_id, title, status: "completed", has_lyrics: true, ...extra });
const songs = [song("s1", "Rated", { difficulty: { stars: 3, notes_per_second: 2 } }), song("s2", "Unrated", {})];
setGlobal("fetch", async (url: string) => {
  if (url.startsWith("/api/v1/songs")) return reply(songs);
  if (url.startsWith("/api/v1/music/files")) return reply({ configured: true, total: 0, files: [] });
  return reply({}, { status: 401 });
});

await import("../js/home-page.js");
await settle(5);

test("a rated song shows its difficulty stars beside its name, and says what they mean", () => {
  const [rated, unrated] = page.el("library-rows").children.map((r) => must(r.children[1]).children);
  assert.equal(rated?.length, 2, "the name, then the stars");
  const mark = must(rated?.[1]);
  assert.equal(mark.textContent, "★★★☆☆");
  assert.equal(mark.className, "stars");
  assert.equal(mark.title, "Difficulty 3 of 5: 2 notes a second");
  assert.equal(mark.attributes["aria-label"], mark.title);
  assert.equal(unrated?.length, 1);
});
