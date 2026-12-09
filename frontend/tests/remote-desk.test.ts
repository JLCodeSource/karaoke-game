// The remote asks the TV for a mic code and leaves the TV, through its seat at the desk.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRemote, type RemoteScreen } from "../js/remote.js";
import type { QueueClient } from "../js/queue.js";

function harness() {
  const log: string[] = [];
  const queue = {
    list: async () => ({ version: 1, turns: [] }),
    subscribe: () => () => void log.push("queue stopped"),
  } as unknown as QueueClient;
  const screen: RemoteScreen = {
    show: () => {},
    results: () => {},
    notice: (text) => void log.push(`notice: ${text}`),
    problem: (text) => void log.push(`problem: ${text}`),
    confirming: () => {},
    left: () => void log.push("left"),
  };
  const desk = { askMic: async () => void log.push("asked"), leave: async () => void log.push("left the desk") };
  const remote = createRemote({ queue, screen, listSongs: async () => [], desk });
  return { remote, log };
}

test("'Add a mic' asks the desk, and tells the person where the code is", async () => {
  const { remote, log } = harness();
  await remote.addMic();
  assert.equal(log[0], "asked");
  assert.match(log[1] ?? "", /^notice: .*code is on the TV/);
});

test("'Disconnect' stops listening, leaves the desk, then takes the person back to the app", async () => {
  const { remote, log } = harness();
  remote.start();
  await remote.disconnect();
  assert.deepEqual(log.filter((line) => !line.startsWith("problem")), ["queue stopped", "left the desk", "left"]);
});

test("a remote with no desk (the queue only) still disconnects and goes back", async () => {
  const log: string[] = [];
  const screen: RemoteScreen = { show: () => {}, results: () => {}, notice: () => {}, problem: () => {}, confirming: () => {}, left: () => void log.push("left") };
  const queue = { list: async () => ({ version: 1, turns: [] }), subscribe: () => () => {} } as unknown as QueueClient;
  const remote = createRemote({ queue, screen, listSongs: async () => [] });
  await remote.addMic();
  await remote.disconnect();
  assert.deepEqual(log, ["left"]);
});
