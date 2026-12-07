// Judgements in TV mode (?tv=1): the flash shows there too, and the TV styles size it for the room.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, manualIntervals, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&fakemic=1&tv=1&singer=Ann");
const { page } = player;
const singer = manualIntervals();
const frame = { postMessage: () => {} };
setGlobal("window", { ...(globalThis as unknown as { window: object }).window, parent: frame });
setGlobal("navigator", {});
setGlobal("fetch", fetchStub((url) => (url === "/songs/s1" ? reply(songPayload()) : reply({}, { status: 404 }))));
await import("../js/app.js");
await settle();
const audio = page.el("audio");

test("on the TV a note's judgement flashes as it ends", async () => {
  await audio.fire("play");
  for (let t = 1; t < 2; t += 0.1) {
    audio.currentTime = t;
    singer.tick();
    player.frame();
  }
  assert.match(page.el("note-flash").className, /^show judgement-/);
});

test("the TV styles keep the flash visible and make it larger", () => {
  const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
  const css = readFileSync(new URL("../css/player.css", import.meta.url), "utf8"); // the page's rules
  assert.match(css, /body\.tv #note-flash \{[^}]*font-size/);
  assert.doesNotMatch(css, /body\.tv[^{]*#note-flash[^{]*\{[^}]*display:\s*none/);
});
