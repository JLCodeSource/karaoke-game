import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeOption, installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

const page = installPage(["song", "start", "duration", "stem", "score", "save", "status", "excerpt", "choices", "rate", "audio", "song-links", "sing-link", "notes-link"], { song: "select", audio: "audio" });
setGlobal("Option", FakeOption);

test("a library that cannot be loaded says so, and choosing no song leaves the page quiet", async () => {
  setGlobal("fetch", async () => reply({}, { status: 503 }));
  await import("../js/lab-page.js");
  await settle(3);
  assert.equal(page.el("status").textContent, "Could not load the library: the library answered 503");
  page.el("song").value = "";
  await page.el("song").fire("change");
  assert.equal(page.el("choices").children.length, 0);
  assert.equal(page.el("rate").hidden, true);
});
