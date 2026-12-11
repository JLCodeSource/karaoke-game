import { test } from "node:test";
import assert from "node:assert/strict";
import { CONTROLS, controlMessage, controlsFor, parseControl } from "../js/controls.js";

const ids = (controls: readonly { id: string }[]): string[] => controls.map((c) => c.id);

test("one list names every control of a playing page", () => {
  assert.deepEqual(ids(CONTROLS), ["play", "pause", "back5", "forward5", "vocals", "vocalsLevel", "voiceLevel", "backingLevel", "scene", "next", "skip"]);
  assert.equal(new Set(ids(CONTROLS)).size, CONTROLS.length);
  assert.ok(CONTROLS.every((c) => c.label.length > 0));
});

test("a role gets its own controls and those of the roles below it", () => {
  assert.deepEqual(ids(controlsFor("anyone")), ["backingLevel", "scene", "next", "skip"]);
  assert.deepEqual(ids(controlsFor("singer")), ids(CONTROLS));
  assert.deepEqual(ids(controlsFor("host")), ids(CONTROLS));
});

test("a control is sent as one message, with the value its kind takes", () => {
  assert.deepEqual(controlMessage("play"), { type: "control", id: "play" });
  assert.deepEqual(controlMessage("voiceLevel", 0.5), { type: "control", id: "voiceLevel", value: 0.5 });
  for (const message of [controlMessage("play"), controlMessage("vocals", true), controlMessage("backingLevel", 0), controlMessage("scene", "city")]) {
    assert.deepEqual(parseControl(message), message);
  }
});

test("anything else is no control", () => {
  const junk: unknown[] = [null, "play", {}, { type: "control" }, { type: "control", id: "explode" }, { type: "other", id: "play" }];
  const wrongValue: unknown[] = [
    { type: "control", id: "vocals" },
    { type: "control", id: "vocals", value: 1 },
    { type: "control", id: "voiceLevel", value: 1.5 },
    { type: "control", id: "voiceLevel", value: -0.1 },
    { type: "control", id: "voiceLevel", value: Number.NaN },
    { type: "control", id: "scene", value: "" },
  ];
  for (const data of [...junk, ...wrongValue]) assert.equal(parseControl(data), null, JSON.stringify(data));
});
