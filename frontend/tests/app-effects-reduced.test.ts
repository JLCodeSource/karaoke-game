// Hit effects stay off when the system asks for reduced motion, even with the setting on.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { effectsPage } from "./effects-page.ts";

const { player, fx, singUntil } = effectsPage("?id=s1&fakemic=1&singer=Ann", { reducedMotion: true });
manualTimers();
await import("../js/app.js");
await settle();

test("with prefers-reduced-motion the Effects checkbox is on yet nothing is drawn", async () => {
  assert.equal(player.page.el("effects").checked, true);
  await player.page.el("audio").fire("play");
  singUntil(5.0);
  assert.deepEqual(fx.rects, []);
  assert.equal(fx.clears, 0);
});
