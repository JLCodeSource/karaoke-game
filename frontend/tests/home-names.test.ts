import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { manualTimers, setGlobal, settle, type FakeElement } from "./fake-dom.ts";
import { HOME_IDS, installHomePage } from "./fake-home.ts";
import { memoryStorage, missingIds, must, reply } from "./helpers.ts";

const page = installHomePage();
const timers = manualTimers();
setGlobal("sessionStorage", memoryStorage({}));
for (const id of ["has-lyrics", "has-pitch", "select-all", "name-unknown"]) page.el(id).checked = false;
page.el("lookup-bar").hidden = true;

interface File {
  file_id: number;
  path: string;
  root_path: string;
  title: string;
  artist: string | null;
  name_unknown: boolean;
  renamed_from: string | null;
  lyrics: null;
  has_pitch: false;
  song_id: null;
}
const file = (id: number, title: string, fields: Partial<File> = {}): File => ({
  file_id: id,
  path: `Disc/${title}.mp3`,
  root_path: `Disc/${title}.mp3`,
  title,
  artist: null,
  name_unknown: false,
  renamed_from: null,
  lyrics: null,
  has_pitch: false,
  song_id: null,
  ...fields,
});
let files = [file(1, "Track 01", { name_unknown: true }), file(2, "Echo", { artist: "Night Choir" })];
let canRename = true;
let lookupFailed = false;
let posts: { url: string; body: unknown }[] = [];
let refused: string | null = null;
let listed = 0;
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  if (url.endsWith("/names")) {
    const candidates = lookupFailed ? [] : [{ title: "Blue Harbour", artist: "The Paper Lanterns", source: "playlist", score: 0.85, length: 215 }];
    return reply({ candidates, online: true, lookup_failed: lookupFailed, can_rename: canRename });
  }
  if (url.endsWith("/name") || url.endsWith("/undo")) {
    posts.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
    if (refused) return reply({ detail: refused }, { status: 409 });
    return reply(file(1, "Blue Harbour", { artist: "The Paper Lanterns" }));
  }
  if (url.startsWith("/api/v1/music/files")) {
    listed++;
    return reply({ configured: true, total: files.length, files });
  }
  if (url.startsWith("/api/v1/songs")) return reply([]);
  return reply({ player_id: "p", name: "Ann", host: true });
});

await import("../js/home-page.js");
await settle(5);

const rows = () => page.el("library-rows").children;
const what = (row: number) => must(rows()[row]).children[1] as FakeElement;
const button = (within: FakeElement, words: string): FakeElement => must(within.querySelectorAll("button").find((b) => b.textContent === words));
const hasButton = (within: FakeElement, words: string): boolean => within.querySelectorAll("button").some((b) => b.textContent === words);
const status = () => page.el("status").textContent;
/** Read the library again, as a new search does (it waits out the typing pause first). */
const reread = async () => {
  await page.el("search").fire("input");
  await timers.run();
  await settle(5);
};

test("the page has the Name unknown filter", () => {
  assert.deepEqual(missingIds(readFileSync(new URL("../index.html", import.meta.url), "utf8"), HOME_IDS), []);
});

test("the Name unknown filter keeps only the files whose name is unknown", async () => {
  assert.equal(rows().length, 2);
  page.el("name-unknown").checked = true;
  await page.el("name-unknown").fire("change");
  assert.equal(rows().length, 1);
  assert.match(what(0).textContent, /Track 01/);
  assert.match(status(), /1 of 2 songs/);
});

test("a host finds the name of an unknown file and sees its candidates", async () => {
  await button(what(0), "Find the name").fire("click");
  await settle(5);
  assert.match(what(0).textContent, /The Paper Lanterns - Blue Harbour/);
  assert.match(what(0).textContent, /playlist/);
  assert.equal(hasButton(what(0), "Use this"), true);
});

test("Use this keeps the name and reads the library again, without renaming unless asked", async () => {
  posts = [];
  listed = 0;
  files = [file(1, "Blue Harbour", { artist: "The Paper Lanterns" }), file(2, "Echo", { artist: "Night Choir" })];
  await button(what(0), "Use this").fire("click");
  await settle(8);
  assert.deepEqual(posts, [{ url: "/api/v1/music/files/1/name", body: { title: "Blue Harbour", artist: "The Paper Lanterns", rename: false } }]);
  assert.match(status(), /Blue Harbour/);
  assert.ok(listed >= 1, "the library is read again");
});

test("renaming the file is a separate, warned choice that is off until ticked", async () => {
  files = [file(1, "Track 01", { name_unknown: true }), file(2, "Echo", { artist: "Night Choir" })];
  page.el("name-unknown").checked = false;
  await page.el("name-unknown").fire("change");
  await reread();
  await button(what(0), "Find the name").fire("click");
  await settle(5);
  const panel = what(0);
  assert.match(panel.textContent, /Also rename the file/);
  assert.match(panel.textContent, /changes your music library outside the game/);
  assert.match(panel.textContent, /other apps will see the new name/);
  const box = must(panel.querySelectorAll("input").find((i) => i.attributes.type === "checkbox"));
  assert.equal(box.checked, false);
  box.checked = true;
  posts = [];
  await button(panel, "Use this").fire("click");
  await settle(8);
  assert.deepEqual(posts[0]?.body, { title: "Blue Harbour", artist: "The Paper Lanterns", rename: true });
});

test("a refused rename says why and the name is not reported as saved", async () => {
  files = [file(1, "Track 01", { name_unknown: true })];
  await reread();
  await button(what(0), "Find the name").fire("click");
  await settle(5);
  const box = must(what(0).querySelectorAll("input").find((i) => i.attributes.type === "checkbox"));
  box.checked = true;
  refused = "A file with that name is already in the folder";
  await button(what(0), "Use this").fire("click");
  await settle(8);
  assert.match(status(), /already in the folder/);
  refused = null;
});

test("with renaming off the option is hidden and says who can turn it on", async () => {
  canRename = false;
  await button(what(0), "Find the name").fire("click");
  await settle(5);
  assert.equal(what(0).querySelectorAll("input").some((i) => i.attributes.type === "checkbox"), false);
  assert.match(what(0).textContent, /Renaming files is off/);
  assert.match(what(0).textContent, /administrator/);
  canRename = true;
});

test("a failed online lookup is said, not shown as nothing found", async () => {
  lookupFailed = true;
  await button(what(0), "Find the name").fire("click");
  await settle(5);
  assert.match(what(0).textContent, /lookup failed/i);
  assert.equal(hasButton(what(0), "Use this"), false);
  lookupFailed = false;
});

test("a file the game renamed offers Undo, which renames it back", async () => {
  files = [file(1, "Blue Harbour", { artist: "The Paper Lanterns", renamed_from: "Track 01.mp3" })];
  await reread();
  posts = [];
  assert.equal(hasButton(what(0), "Undo rename"), true);
  await button(what(0), "Undo rename").fire("click");
  await settle(8);
  assert.deepEqual(posts.map((p) => p.url), ["/api/v1/music/files/1/name/undo"]);
});
