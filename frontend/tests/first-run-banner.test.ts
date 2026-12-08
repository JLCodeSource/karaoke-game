// The library's pointer to the first-run guide: shown for a fresh install, never for an existing one.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";
import { showBanner } from "../js/first-run-banner.ts";

function open(answer: { host_exists: boolean; music_mounted: boolean; folders_chosen: boolean } | number) {
  const page = installPage(["first-run", "first-run-text", "manage-folders"], { "first-run": "aside", "manage-folders": "a" });
  page.el("manage-folders").href = "music.html";
  page.el("first-run").hidden = true;
  setGlobal("fetch", async () => (typeof answer === "number" ? reply({}, { status: answer }) : reply(answer)));
  return page;
}

test("a fresh install shows the pointer, in words about creating the first host", async () => {
  const page = open({ host_exists: false, music_mounted: false, folders_chosen: false });
  await showBanner();
  assert.equal(page.el("first-run").hidden, false);
  assert.match(page.el("first-run-text").textContent, /first host/);
});

test("a host with music mounted and no folder chosen is pointed at choosing folders", async () => {
  const page = open({ host_exists: true, music_mounted: true, folders_chosen: false });
  await showBanner();
  assert.equal(page.el("first-run").hidden, false);
  assert.match(page.el("first-run-text").textContent, /choose which folders/);
});

test("an install with a host and folders never sees it", async () => {
  const page = open({ host_exists: true, music_mounted: true, folders_chosen: true });
  await showBanner();
  assert.equal(page.el("first-run").hidden, true);
});

test("a server that cannot say leaves the library as it was", async () => {
  const page = open(500);
  await showBanner();
  assert.equal(page.el("first-run").hidden, true);
});

test("the library page runs the banner when it loads", async () => {
  const page = open({ host_exists: false, music_mounted: false, folders_chosen: false });
  await import("../js/first-run-banner-page.js");
  await settle(4);
  assert.equal(page.el("first-run").hidden, false);
});

test("the library's link to the music folders leads to the guide while nobody is a host", async () => {
  const page = open({ host_exists: false, music_mounted: true, folders_chosen: false });
  await showBanner();
  assert.equal(page.el("manage-folders").href, "welcome.html");
});

test("once there is a host, the link goes on to the music page, which explains itself", async () => {
  const page = open({ host_exists: true, music_mounted: true, folders_chosen: true });
  await showBanner();
  assert.equal(page.el("manage-folders").href, "music.html");
});
