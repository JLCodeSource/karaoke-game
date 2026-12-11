// "Take over": another phone asks for the turn being sung, and the phone that queued it agrees or not.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import type { QueueClient, Turn } from "../js/queue.js";
import { createRemote, remoteView, type RemoteScreen } from "../js/remote.js";
import { missingIds } from "./helpers.ts";

const now: Turn = { entry_id: "a", song_id: "s-a", title: "Song a", singers: ["Ann", "Cat"], status: "singing", takeover_seconds: 20 };

test("only another phone is offered the take-over, and only the queuer's phone is asked", () => {
  assert.equal(remoteView([now]).takeover, true);
  assert.equal(remoteView([{ ...now, mine: true }]).takeover, false);
  assert.equal(remoteView([{ ...now, takeover_seconds: null }]).takeover, false);
  assert.equal(remoteView([{ ...now, mine: true, takeover_by: "Bob" }]).asking, "Bob");
  assert.equal(remoteView([{ ...now, takeover_by: "Bob" }]).asking, null, "a host's phone is not the queuer's");
});

function setup(turn: Turn) {
  const calls: unknown[][] = [];
  const said: (string | null)[] = [];
  const queue = {
    list: async () => ({ version: 1, turns: [turn] }),
    takeover: async (id: string, name: string) => {
      calls.push(["takeover", id, name]);
      return null;
    },
    answer: async (id: string, accept: boolean) => {
      calls.push(["answer", id, accept]);
      return null;
    },
  } as unknown as QueueClient;
  const screen: RemoteScreen = { show: () => {}, results: () => {}, notice: (text) => void said.push(text), problem: (text) => void said.push(text), confirming: () => {}, left: () => {} };
  return { remote: createRemote({ queue, screen, listSongs: async () => [], setTimer: () => 0, clearTimer: () => {} }), calls, said };
}

test("asking sends the first name typed and says who has to agree", async () => {
  const { remote, calls, said } = setup(now);
  await remote.refresh();
  await remote.takeOver(" Bob ");
  assert.deepEqual(calls, [["takeover", "a", "Bob"]]);
  assert.equal(said.at(-1), "Asked. The phone that queued it decides.");
});

test("the queuer answers", async () => {
  const { remote, calls } = setup({ ...now, mine: true, takeover_by: "Bob" });
  await remote.refresh();
  await remote.answer(true);
  await remote.answer(false);
  assert.deepEqual(calls, [["answer", "a", true], ["answer", "a", false]]);
});

test("the page has what the script draws", () => {
  const html = readFileSync(new URL("../remote.html", import.meta.url), "utf8");
  assert.deepEqual(missingIds(html, ["remote-takeover", "remote-asking", "remote-asking-text", "remote-allow", "remote-refuse"]), []);
});
