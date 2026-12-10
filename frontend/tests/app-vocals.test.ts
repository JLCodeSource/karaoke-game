// The Vocals toggle in the main controls: one press brings the original singer in, another takes them out, and it
// stays in step with the level slider and the Hear picker in More.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { installSongPlayer } from "./player-page.ts";

const player = installSongPlayer("?id=s1");
const { page } = player;
manualTimers();
await import("../js/app.js");
await settle();

const vocals = page.el("vocals");
const level = page.el("guide");
const saved = (): number => (JSON.parse(player.local.data.get("mixLevels:s1") ?? "{}") as { guide?: number }).guide ?? -1;

test("a song with vocals shows the control, off to begin with", () => {
  assert.equal(page.el("guide-box").hidden, false);
  assert.equal(vocals.attributes["aria-pressed"], "false");
});

test("a press turns the vocals on at half level; another turns them off", async () => {
  await vocals.fire("click");
  assert.equal(level.value, "0.5");
  assert.equal(saved(), 0.5);
  assert.equal(vocals.attributes["aria-pressed"], "true");
  assert.equal(page.el("mix-mode").value, "custom");
  await vocals.fire("click");
  assert.equal(level.value, "0");
  assert.equal(saved(), 0);
  assert.equal(vocals.attributes["aria-pressed"], "false");
});

test("turned back on, the vocals return at the level the singer last set", async () => {
  level.value = "0.8";
  await level.fire("input");
  assert.equal(vocals.attributes["aria-pressed"], "true", "the slider turns it on");
  await vocals.fire("click");
  await vocals.fire("click");
  assert.equal(saved(), 0.8);
});

test("Hear in More moves the toggle too", async () => {
  const mode = page.el("mix-mode");
  mode.value = "backing";
  await mode.fire("change");
  assert.equal(vocals.attributes["aria-pressed"], "false");
  mode.value = "both";
  await mode.fire("change");
  assert.equal(vocals.attributes["aria-pressed"], "true");
});
