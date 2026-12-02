// Hit effects in the player: particles burst on the effects canvas as notes are hit, the Effects checkbox turns them off
// and is remembered, and the player.html markup is in place.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { manualTimers, settle } from "./fake-dom.ts";
import { effectsPage } from "./effects-page.ts";

const { player, fx, singUntil } = effectsPage("?id=s1&fakemic=1&singer=Ann");
const { page } = player;
manualTimers();
await import("../js/app.js");
await settle();
const audio = page.el("audio");

test("hitting notes bursts particles on the effects canvas", async () => {
  await page.el("play").fire("click");
  await audio.fire("play");
  singUntil(1.5);
  assert.deepEqual(fx.rects, [], "nothing before a note has ended");
  singUntil(3.0);
  assert.ok(fx.rects.length > 0, "a hit note drew particles");
});

test("turning Effects off stops new bursts and is remembered for next time", async () => {
  const box = page.el("effects");
  box.checked = false;
  await box.fire("change");
  assert.equal(player.local.data.get("karaoke.effects"), "0");
  await page.el("restart").fire("click");
  await audio.fire("play");
  const seen = fx.rects.length;
  singUntil(5.0);
  assert.equal(fx.rects.length, seen, "no particles with Effects off");
});

test("the sound setting starts off and is remembered once turned on", async () => {
  const box = page.el("effects-sound");
  assert.equal(box.checked, false);
  box.checked = true;
  await box.fire("change");
  assert.equal(player.local.data.get("karaoke.effects-sound"), "1");
});

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
const css = readFileSync(new URL("../css/player.css", import.meta.url), "utf8"); // the page's rules

test("the effects canvas sits over the roll without catching the pointer, and the TV scales nothing away", () => {
  assert.ok(html.indexOf('id="fx"') > html.indexOf('id="roll"') && html.indexOf('id="fx"') < html.indexOf('id="lyrics"'));
  assert.match(css, /#fx \{[^}]*pointer-events: none/);
  assert.doesNotMatch(css, /body\.tv[^{]*#fx[^{]*\{[^}]*display:\s*none/);
});
