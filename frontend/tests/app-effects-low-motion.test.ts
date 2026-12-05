// Hit effects stay off while the player's Low motion setting is on, even with Effects ticked.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { effectsPage } from "./effects-page.ts";

const { player, fx, singUntil } = effectsPage("?id=s1&fakemic=1&singer=Ann");
player.local.setItem("karaoke.low-motion", "1");
manualTimers();
await import("../js/app.js");
await settle();

test("with Low motion on the Effects checkbox stays ticked yet nothing is drawn", async () => {
  assert.equal(player.page.el("effects").checked, true);
  await player.page.el("play").fire("click");
  await player.page.el("audio").fire("play");
  singUntil(5.0);
  assert.deepEqual(fx.rects, []);
  assert.equal(fx.clears, 0);
});
