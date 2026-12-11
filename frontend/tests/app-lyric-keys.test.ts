// A lyric line is looped from the keyboard as it is by a click.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { installSongPlayer } from "./player-page.ts";

const { page } = installSongPlayer("?id=s1");
await import("../js/app.js");
await settle();
const lines = page.el("lyrics").children;
const press = (line: number, key: string, shiftKey = false) => page.el("lyrics").fire("keydown", { key, shiftKey, target: lines[line] as unknown as EventTarget });
const looped = () => lines.map((line) => line.attributes["aria-pressed"]);

test("Enter loops the focused line, and Shift with space loops on to another", async () => {
  const event = await press(0, "Enter");
  assert.equal(event.defaultPrevented, true);
  assert.deepEqual(looped(), ["true", "false", "false"]);
  await press(2, " ", true);
  assert.deepEqual(looped(), ["true", "true", "true"]);
});

test("other keys are left to the page", async () => {
  const event = await press(1, "Tab");
  assert.equal(event.defaultPrevented, false);
});
