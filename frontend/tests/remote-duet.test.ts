// "Join as duet": another phone is offered the turn being sung, for as long as the queue says.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import type { QueueClient, Turn } from "../js/queue.js";
import { createRemote, remoteView, type RemoteScreen, type RemoteView } from "../js/remote.js";
import { settle } from "./fake-dom.ts";
import { missingIds } from "./helpers.ts";

const now: Turn = { entry_id: "a", song_id: "s-a", title: "Song a", singers: ["Ann"], status: "singing", duet_seconds: 20 };

test("only another phone's turn that still has a place is offered", () => {
  assert.equal(remoteView([now]).duet, true);
  assert.equal(remoteView([{ ...now, mine: true }]).duet, false, "its own singer holds this phone");
  assert.equal(remoteView([{ ...now, duet_seconds: null }]).duet, false);
  assert.equal(remoteView([]).duet, false);
});

function setup(turns: Turn[]) {
  const joined: [string, string][] = [];
  const said: (string | null)[] = [];
  const problems: (string | null)[] = [];
  const views: RemoteView[] = [];
  const timers: { fn: () => void; ms: number }[] = [];
  const queue = {
    list: async () => ({ version: 1, turns }),
    join: async (id: string, name: string) => {
      joined.push([id, name]);
      return null;
    },
  } as unknown as QueueClient;
  const screen: RemoteScreen = {
    show: (view) => void views.push(view),
    results: () => {},
    notice: (text) => void said.push(text),
    problem: (text) => void problems.push(text),
    confirming: () => {},
    left: () => {},
  };
  const remote = createRemote({ queue, screen, listSongs: async () => [], setTimer: (fn, ms) => timers.push({ fn, ms }), clearTimer: () => {} });
  return { remote, joined, said, problems, views, timers };
}

test("joining sends the first name in the who-sings box", async () => {
  const { remote, joined, said } = setup([now]);
  await remote.refresh();
  await remote.join(" Bob, Cat ");
  assert.deepEqual(joined, [["a", "Bob"]]);
  assert.equal(said.at(-1), "You're in: sing along with Ann");
});

test("joining needs a name", async () => {
  const { remote, joined, problems } = setup([now]);
  await remote.refresh();
  await remote.join("  ");
  assert.deepEqual(joined, []);
  assert.equal(problems.at(-1), "Type your name under Add a song first.");
});

test("the offer is withdrawn when its time runs out, with no queue event to say so", async () => {
  const turns = [now];
  const { remote, views, timers } = setup(turns);
  await remote.refresh();
  assert.equal(timers.at(-1)?.ms, 21000);
  turns[0] = { ...now, duet_seconds: null };
  timers.at(-1)?.fn();
  await settle();
  assert.equal(views.at(-1)?.duet, false);
});

test("the page has the button the script draws", () => {
  const html = readFileSync(new URL("../remote.html", import.meta.url), "utf8");
  assert.deepEqual(missingIds(html, ["remote-duet"]), []);
});
