// Hit effects on the TV (?tv=1): they show there too, with bigger particles than on a laptop.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { effectsPage } from "./effects-page.ts";
import { PARTICLE_SIZE } from "../js/effects.js";

const { player, fx, singUntil } = effectsPage("?id=s1&fakemic=1&tv=1&singer=Ann");
manualTimers();
await import("../js/app.js");
await settle();

test("on the TV the particles are drawn larger than on a laptop", async () => {
  await player.page.el("audio").fire("play");
  singUntil(3.0);
  assert.ok(fx.rects.length > 0);
  assert.ok(Math.min(...fx.rects) > PARTICLE_SIZE, "scaled up for the room");
});
