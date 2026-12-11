import { test } from "node:test";
import assert from "node:assert/strict";
import type { SongSummary } from "../js/library.js";
import { QueueUnavailable, type QueueClient, type Turn } from "../js/queue.js";
import { CONFIRM_MS, RESULT_LIMIT, createRemote, remoteView, type RemoteScreen, type RemoteView, type SongChoice } from "../js/remote.js";

const turn = (id: string, status: string, singers: string[] = []): Turn => ({ entry_id: id, song_id: `s-${id}`, title: `Song ${id}`, singers, status });

test("the remote shows the singing turn and each waiting turn with the moves it can make", () => {
  const view = remoteView([turn("a", "singing"), turn("b", "waiting"), turn("c", "waiting"), turn("d", "waiting")]);
  assert.equal(view.now?.entry_id, "a");
  assert.deepEqual(view.waiting.map((w) => [w.turn.entry_id, w.canUp, w.canDown]), [["b", false, true], ["c", true, true], ["d", true, false]]);
});

test("a guest may change only the turns this browser queued; a host may change any", () => {
  const turns = [turn("a", "singing"), turn("b", "waiting"), { ...turn("c", "waiting"), mine: true }];
  assert.deepEqual(remoteView(turns).waiting.map((w) => [w.turn.entry_id, w.canChange]), [["b", false], ["c", true]]);
  assert.deepEqual(remoteView(turns, true).waiting.map((w) => [w.turn.entry_id, w.canChange]), [["b", true], ["c", true]]);
});

test("the remote takes the queue's word that this browser is a host's", async () => {
  const { remote, views } = setup([turn("b", "waiting")], [], { host: true });
  await remote.refresh();
  assert.deepEqual(views.at(-1)?.waiting.map((w) => w.canChange), [true]);
});

test("the big button: skip while someone sings, start when nobody does, nothing when nobody waits", () => {
  assert.deepEqual(remoteView([turn("a", "singing"), turn("b", "waiting")]).next, { text: "Skip to the next turn", disabled: false });
  assert.deepEqual(remoteView([turn("a", "singing")]).next, { text: "Finish this turn", disabled: false });
  assert.deepEqual(remoteView([turn("b", "waiting")]).next, { text: "Start the first turn", disabled: false });
  assert.deepEqual(remoteView([]).next, { text: "Nobody is waiting", disabled: true });
});

/** A queue and a song library the test changes by hand, and a screen that records what it was told. */
function setup(initial: Turn[] = [], songs: SongSummary[] = [], { host = false } = {}) {
  let turns = initial;
  let fail: Error | null = null;
  const calls: unknown[][] = [];
  const listeners: (() => void)[] = [];
  const queue = {
    list: async () => {
      if (fail) throw fail;
      return { version: 1, turns, host };
    },
    add: async (...args: unknown[]) => (calls.push(["add", ...args]), (fail ? Promise.reject(fail) : null)),
    move: async (...args: unknown[]) => (calls.push(["move", ...args]), fail ? Promise.reject(fail) : null),
    join: async () => null,
    takeover: async () => null,
    answer: async () => null,
    remove: async (...args: unknown[]) => (calls.push(["remove", ...args]), fail ? Promise.reject(fail) : null),
    next: async () => (calls.push(["next"]), fail ? Promise.reject(fail) : turns.find((t) => t.status === "waiting") ?? null),
    subscribe: (fn: () => void) => (listeners.push(fn), () => void calls.push(["unsubscribe"])),
  } as unknown as QueueClient;
  const views: RemoteView[] = [];
  const shownResults: SongChoice[][] = [];
  const emptyLines: string[] = [];
  const notices: (string | null)[] = [];
  const problems: (string | null)[] = [];
  const confirms: boolean[] = [];
  const screen: RemoteScreen = {
    show: (v) => void views.push(v),
    results: (r, empty) => void (shownResults.push(r), emptyLines.push(empty)),
    notice: (t) => void notices.push(t),
    problem: (t) => void problems.push(t),
    confirming: (on) => void confirms.push(on),
    left: () => {},
  };
  const asked: string[] = [];
  const timers: { fn: () => void; ms: number; live: boolean }[] = [];
  const remote = createRemote({
    queue,
    screen,
    listSongs: async (params) => {
      asked.push(String(params));
      if (fail) throw fail;
      return songs;
    },
    setTimer: (fn, ms) => timers.push({ fn, ms, live: true }) - 1,
    clearTimer: (h) => {
      const t = timers[h as number];
      if (t) t.live = false;
    },
  });
  return {
    remote,
    calls,
    views,
    shownResults,
    emptyLines,
    notices,
    problems,
    confirms,
    asked,
    timers,
    set: (t: Turn[]) => void (turns = t),
    breakIt: (e: Error | null) => void (fail = e),
    event: () => listeners.forEach((fn) => fn()),
  };
}

const song = (id: string, status = "completed", extra: Partial<SongSummary> = {}): SongSummary => ({ song_id: id, title: `Tune ${id}`, artist: "Nobody", status, has_lyrics: true, ...extra });

test("refresh draws the queue; trouble is shown and cleared", async () => {
  const t = setup([turn("a", "singing")]);
  await t.remote.refresh();
  assert.equal(t.views[0]?.now?.entry_id, "a");
  t.breakIt(new QueueUnavailable("x"));
  await t.remote.refresh();
  assert.equal(t.problems.at(-1), "The shared queue needs the catalog database.");
  t.breakIt(null);
  await t.remote.refresh();
  assert.equal(t.problems.at(-1), null);
});

test("following the queue: every event redraws, and stopping unsubscribes", async () => {
  const t = setup([turn("a", "singing")]);
  const stop = t.remote.start();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(t.views.length, 1);
  t.set([turn("b", "singing")]);
  t.event();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(t.views.at(-1)?.now?.entry_id, "b");
  stop();
  assert.deepEqual(t.calls.at(-1), ["unsubscribe"]);
});

test("searching asks the server and lists songs a phone can add, with what makes the rest unavailable", async () => {
  const t = setup([], [song("1"), song("2", "processing"), song("3", "completed", { has_lyrics: false })]);
  await t.remote.search("tune");
  assert.equal(t.asked[0], "q=tune&sort=title");
  assert.deepEqual(t.shownResults[0]?.map((s) => [s.song_id, s.label, s.playable, s.badges]), [
    ["1", "Tune 1 - Nobody", true, ["lyrics"]],
    ["2", "Tune 2 - Nobody", false, ["lyrics", "being prepared"]],
    ["3", "Tune 3 - Nobody", true, ["no lyrics"]],
  ]);
});

test("a search lists at most a screenful, and an empty search lists the library", async () => {
  const many = Array.from({ length: RESULT_LIMIT + 5 }, (_, i) => song(String(i)));
  const t = setup([], many);
  await t.remote.search("");
  assert.equal(t.asked[0], "sort=title");
  assert.equal(t.shownResults[0]?.length, RESULT_LIMIT);
});

// design audit R1: in an empty library "No songs match." reads as a failed search, and gives no way on
test("an empty library says there are no songs yet and where to add them; an empty search says what was searched", async () => {
  const t = setup([], []);
  await t.remote.search("");
  assert.equal(t.emptyLines.at(-1), "No songs yet. Add songs on the computer, from Add a song or Your music.");
  await t.remote.search("  zebra ");
  assert.equal(t.emptyLines.at(-1), 'No songs match "zebra".');
});

test("a search that fails says so", async () => {
  const t = setup();
  t.breakIt(new Error("no catalog"));
  await t.remote.search("x");
  assert.equal(t.problems.at(-1), "no catalog");
});

test("adding a turn queues the song for the singers typed, says so, and clears old trouble", async () => {
  const t = setup();
  await t.remote.add({ song_id: "s1", label: "Tune 1 - Nobody", playable: true, badges: [] }, "Ann & Bob", true);
  assert.deepEqual(t.calls[0], ["add", "s1", ["Ann", "Bob"], { fair: true }]);
  assert.equal(t.notices.at(-1), "Added Tune 1 - Nobody for Ann & Bob");
  assert.equal(t.problems.at(-1), null);
  await t.remote.add({ song_id: "s2", label: "Tune 2", playable: true, badges: [] }, "", false);
  assert.deepEqual(t.calls[1], ["add", "s2", [], { fair: false }]);
  assert.equal(t.notices.at(-1), "Added Tune 2 for Anyone");
});

test("a song the server refuses is explained", async () => {
  const t = setup();
  t.breakIt(new Error("Song is not ready to sing (processing)"));
  await t.remote.add({ song_id: "s1", label: "Tune 1", playable: true, badges: [] }, "", false);
  assert.equal(t.problems.at(-1), "Song is not ready to sing (processing)");
});

test("skipping while someone sings takes two taps; waiting too long forgets the first", async () => {
  const t = setup([turn("a", "singing"), turn("b", "waiting")]);
  await t.remote.refresh();
  await t.remote.skip();
  assert.deepEqual(t.confirms, [true]);
  assert.ok(!t.calls.some((c) => c[0] === "next"));
  assert.equal(t.timers[0]?.ms, CONFIRM_MS);
  t.timers[0]?.fn(); // too slow
  assert.deepEqual(t.confirms, [true, false]);
  await t.remote.skip(); // starts the wait again
  await t.remote.skip(); // the second tap
  assert.equal(t.calls.filter((c) => c[0] === "next").length, 1);
  assert.equal(t.confirms.at(-1), false);
  assert.equal(t.timers[1]?.live, false);
  assert.equal(t.notices.at(-1), "Next turn: Song b");
});

test("with nobody singing, one tap starts the first turn; with nobody waiting it says so", async () => {
  const t = setup([turn("b", "waiting")]);
  await t.remote.refresh();
  await t.remote.skip();
  assert.deepEqual(t.confirms, []);
  assert.equal(t.calls.filter((c) => c[0] === "next").length, 1);
  t.set([turn("a", "singing")]);
  await t.remote.refresh();
  await t.remote.skip();
  await t.remote.skip();
  assert.equal(t.notices.at(-1), "That was the last turn");
});

test("a skip the server refuses is explained", async () => {
  const t = setup([turn("b", "waiting")]);
  await t.remote.refresh();
  t.breakIt(new Error("queue broke"));
  await t.remote.skip();
  assert.equal(t.problems.at(-1), "queue broke");
});

test("moving and removing turns go to the queue, and a refusal is explained", async () => {
  const t = setup([turn("a", "singing"), turn("b", "waiting")]);
  await t.remote.move("b", -1);
  await t.remote.remove("b");
  assert.deepEqual(t.calls, [["move", "b", -1], ["remove", "b"]]);
  t.breakIt(new Error("No such waiting turn"));
  await t.remote.move("b", 1);
  assert.equal(t.problems.at(-1), "No such waiting turn");
  await t.remote.remove("b");
  assert.equal(t.problems.at(-1), "No such waiting turn");
});
