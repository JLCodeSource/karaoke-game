import { test } from "node:test";
import assert from "node:assert/strict";
import { controlMessage } from "../js/controls.js";
import { applyControl, type PlayingPage } from "../js/play-controls.js";

/** A page that notes what it is asked to do. */
function fakePage(state: { playing?: boolean; vocals?: boolean } = {}): { page: PlayingPage; did: string[] } {
  const did: string[] = [];
  const page: PlayingPage = {
    playing: () => state.playing ?? false,
    togglePlay: () => void did.push("togglePlay"),
    jump: (seconds) => void did.push(`jump ${seconds}`),
    vocalsOn: () => state.vocals ?? false,
    toggleVocals: () => void did.push("toggleVocals"),
    setLevel: (channel, value) => void did.push(`${channel} ${value}`),
    setScene: (id) => {
      did.push(`scene ${id}`);
      return id === "city";
    },
  };
  return { page, did };
}

test("play and pause only act when the song is not already so", () => {
  const stopped = fakePage();
  assert.equal(applyControl(stopped.page, controlMessage("pause")), false);
  assert.equal(applyControl(stopped.page, controlMessage("play")), true);
  assert.deepEqual(stopped.did, ["togglePlay"]);
  const playing = fakePage({ playing: true });
  assert.equal(applyControl(playing.page, controlMessage("play")), false);
  assert.equal(applyControl(playing.page, controlMessage("pause")), true);
  assert.deepEqual(playing.did, ["togglePlay"]);
});

test("the jumps, the levels and the scene reach the page", () => {
  const { page, did } = fakePage();
  for (const message of [controlMessage("back5"), controlMessage("forward5"), controlMessage("backingLevel", 0.4), controlMessage("vocalsLevel", 0.2), controlMessage("scene", "city")]) {
    assert.equal(applyControl(page, message), true, message.id);
  }
  assert.deepEqual(did, ["jump -5", "jump 5", "music 0.4", "guide 0.2", "scene city"]);
  assert.equal(applyControl(page, controlMessage("scene", "nowhere")), false, "an unknown scene");
});

test("the vocals toggle only acts when it changes something", () => {
  const off = fakePage();
  assert.equal(applyControl(off.page, controlMessage("vocals", false)), false);
  assert.equal(applyControl(off.page, controlMessage("vocals", true)), true);
  assert.deepEqual(off.did, ["toggleVocals"]);
});

test("the queue's controls are not the player's", () => {
  const { page, did } = fakePage();
  for (const message of [controlMessage("next"), controlMessage("skip")]) assert.equal(applyControl(page, message), false);
  assert.deepEqual(did, []);
});

test("the voice level is the microphone's channel", () => {
  const { page, did } = fakePage();
  assert.equal(applyControl(page, controlMessage("voiceLevel", 0.9)), true);
  assert.deepEqual(did, ["monitor 0.9"]);
});
