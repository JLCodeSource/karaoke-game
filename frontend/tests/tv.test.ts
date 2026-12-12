import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { QueueUnavailable, type QueueClient, type Turn } from "../js/queue.js";
import { BOARD_MS, RESULTS_MS, UPCOMING_SHOWN, createDirector, headline, remoteLink, tvView, type Scoreboard, type TvScreen, type TvView } from "../js/tv.js";
import type { NightEntry } from "../js/scoreboard.js";
import type { LeaderboardEntry } from "../js/performances.js";

const NIGHT: NightEntry[] = [{ name: "Ann", total: 130, songs: 2, best_combo: 15, perfects: 7 }];
const SONG_BOARD: LeaderboardEntry[] = [{ name: "Bob", score: 91 }];

/** Let pending promises run. */
const tick = (): Promise<void> => new Promise((resolve) => setImmediate(resolve));

const turn = (id: string, status: string, singers: string[] = [], artist: string | null = null): Turn => ({ entry_id: id, song_id: `s-${id}`, title: `Song ${id}`, artist, singers, status });

test("the TV shows the turn being sung, the next few, and how many more wait", () => {
  const turns = [turn("a", "singing"), ...["b", "c", "d", "e", "f", "g"].map((id) => turn(id, "waiting"))];
  const view = tvView(turns);
  assert.equal(view.now?.entry_id, "a");
  assert.deepEqual(view.upcoming.map((t) => t.entry_id), ["b", "c", "d", "e"].slice(0, UPCOMING_SHOWN));
  assert.equal(view.more, 2);
});

test("with nobody singing, the waiting turns are all up next", () => {
  const view = tvView([turn("b", "waiting")]);
  assert.equal(view.now, null);
  assert.deepEqual(view.upcoming.map((t) => t.entry_id), ["b"]);
  assert.equal(view.more, 0);
  assert.deepEqual(tvView([]), { now: null, upcoming: [], more: 0 });
});

test("the big lines: who sings, and the song with its artist", () => {
  assert.deepEqual(headline(turn("a", "singing", ["Ann", "Bob"], "Nobody")), { who: "Ann & Bob", song: "Song a - Nobody" });
  assert.deepEqual(headline(turn("a", "singing")), { who: "Anyone", song: "Song a" });
});

/** A queue the test changes by hand, and a screen that records what it was told. */
function setup(initial: Turn[] = []) {
  let turns = initial;
  let fail: Error | null = null;
  const listeners: (() => void)[] = [];
  const calls: string[] = [];
  let stopped = 0;
  const queue = {
    list: async () => {
      if (fail) throw fail;
      return { version: 1, turns };
    },
    next: async () => {
      calls.push("next");
      return null;
    },
    subscribe: (fn: () => void) => {
      listeners.push(fn);
      return () => void stopped++;
    },
  } as unknown as QueueClient;
  const shown: TvView[] = [];
  const played: (string | null)[] = [];
  const scores: [number | null, boolean][] = [];
  const problems: (string | null)[] = [];
  const boards: (Scoreboard | null)[] = [];
  const asked: string[] = [];
  let gate: Promise<void> = Promise.resolve(); // the scores answer once it opens
  const saved: [string, number, object][] = [];
  let saving: Promise<void> = Promise.resolve(); // a turn's save finishes once it settles
  const source = {
    night: async () => {
      asked.push("night");
      await gate;
      return NIGHT;
    },
    song: async (songId: string) => {
      asked.push(`song ${songId}`);
      return SONG_BOARD;
    },
  };
  const screen: TvScreen = {
    clear() {},
    handover() {},
    scoreboard: (board) => void boards.push(board),
    show: (view) => void shown.push(view),
    play: (t) => void played.push(t?.entry_id ?? null),
    score: (value, final) => void scores.push([value, final]),
    problem: (text) => void problems.push(text),
  };
  const timers: { fn: () => void; ms: number; live: boolean }[] = [];
  const director = createDirector({
    queue,
    screen,
    scores: source,
    saveResult: async (entryId, score, details) => {
      saved.push([entryId, score, details]);
      await saving;
    },
    setTimer: (fn, ms) => timers.push({ fn, ms, live: true }) - 1,
    clearTimer: (h) => {
      const t = timers[h as number];
      if (t) t.live = false;
    },
  });
  return {
    director,
    shown,
    played,
    scores,
    problems,
    calls,
    timers,
    boards,
    asked,
    saved,
    holdSave: () => {
      let settle: (error?: Error) => void = () => {};
      saving = new Promise((resolve, reject) => (settle = (error) => (error ? reject(error) : resolve())));
      return settle;
    },
    holdScores: () => {
      let open = () => {};
      gate = new Promise((resolve) => (open = resolve));
      return () => open();
    },
    set: (next: Turn[]) => void (turns = next),
    breakQueue: (error: Error | null) => void (fail = error),
    event: () => listeners.forEach((fn) => fn()),
    stopped: () => stopped,
    fireTimer: async () => {
      for (const t of timers.filter((x) => x.live)) {
        t.live = false;
        t.fn();
      }
      await tick();
    },
  };
}

test("each change of the singing turn starts it once in the player; an empty queue shows the idle screen", async () => {
  const t = setup([turn("a", "singing"), turn("b", "waiting")]);
  await t.director.refresh();
  await t.director.refresh(); // nothing changed: the song keeps playing
  assert.deepEqual(t.played, ["a"]);
  assert.equal(t.shown.length, 2);
  assert.deepEqual(t.scores, [[null, false]], "a new turn clears the score");
  t.set([turn("b", "singing")]);
  await t.director.refresh();
  assert.deepEqual(t.played, ["a", "b"]);
  t.set([]);
  await t.director.refresh();
  assert.deepEqual(t.played, ["a", "b", null]);
});

test("the live score goes to the screen, and when the song ends the final score stays up before the next turn", async () => {
  const t = setup([turn("a", "singing"), turn("b", "waiting")]);
  await t.director.refresh();
  t.director.report({ source: "karaoke-player", type: "score", score: 40 });
  t.director.report({ source: "karaoke-player", type: "ended", score: 85 });
  t.director.report({ source: "karaoke-player", type: "ended", score: 85 }); // a second one changes nothing
  assert.deepEqual(t.scores.slice(1), [[40, false], [85, true], [85, true]]);
  assert.deepEqual(t.timers.map((x) => x.ms), [RESULTS_MS, BOARD_MS], "the boards come up during the results");
  assert.deepEqual(t.calls, []);
  await t.fireTimer();
  assert.deepEqual(t.calls, ["next"]);
});

test("a little after the song ends, the night's board and the song's all-time board come up, until the next turn", async () => {
  const t = setup([turn("a", "singing"), turn("b", "waiting")]);
  await t.director.refresh();
  assert.deepEqual(t.boards, [null], "no board while someone sings");
  t.director.report({ source: "karaoke-player", type: "ended", score: 85 });
  assert.deepEqual(t.asked, [], "not before the player has had time to save the result");
  await t.fireTimer();
  assert.deepEqual(t.asked, ["night", "song s-a"]);
  assert.deepEqual(t.boards.at(-1), { night: NIGHT, song: { title: "Song a", entries: SONG_BOARD } });
  t.set([turn("b", "singing")]);
  await t.director.refresh();
  assert.equal(t.boards.at(-1), null, "the next singer has the screen");
});

test("with nobody singing, the idle screen shows the night's board alone", async () => {
  const t = setup([]);
  await t.director.refresh();
  await tick();
  assert.deepEqual(t.asked, ["night"]);
  assert.deepEqual(t.boards, [{ night: NIGHT, song: null }]);
});

test("when the song ends, the TV saves its result for the turn, once, and only when there is something to keep", async () => {
  const t = setup([turn("a", "singing"), turn("b", "waiting")]);
  await t.director.refresh();
  t.director.report({ source: "karaoke-player", type: "ended", score: 85, details: { combo: { best: 9 } } });
  t.director.report({ source: "karaoke-player", type: "ended", score: 85, details: { combo: { best: 9 } } });
  assert.deepEqual(t.saved, [["a", 85, { combo: { best: 9 } }]]);
  t.set([turn("b", "singing")]);
  await t.director.refresh();
  t.director.report({ source: "karaoke-player", type: "ended", score: 0 }); // nothing sung
  assert.equal(t.saved.length, 1);
});

test("the boards wait for the turn's result to be saved, and a save that fails is shown", async () => {
  const t = setup([turn("a", "singing"), turn("b", "waiting")]);
  await t.director.refresh();
  const settle = t.holdSave();
  t.director.report({ source: "karaoke-player", type: "ended", score: 85, details: {} });
  await t.fireTimer();
  assert.deepEqual(t.asked, [], "the boards would not have this turn yet");
  settle(new Error("Could not save the score (409)"));
  await tick();
  assert.deepEqual(t.asked, ["night", "song s-a"]);
  assert.equal(t.problems.at(-1), "Could not save the score (409)");
});

test("a board that arrives after the next turn has started is not shown", async () => {
  const t = setup([]);
  const open = t.holdScores();
  await t.director.refresh();
  t.set([turn("a", "singing")]);
  await t.director.refresh();
  open();
  await tick();
  assert.deepEqual(t.boards, [null]);
});

test("a skip from a phone during the results cancels the TV's own move to the next turn", async () => {
  const t = setup([turn("a", "singing"), turn("b", "waiting")]);
  await t.director.refresh();
  t.director.report({ source: "karaoke-player", type: "ended", score: 85 });
  t.set([turn("b", "singing")]); // the phone pressed Next
  await t.director.refresh();
  assert.equal(t.timers[0]?.live, false);
  await t.fireTimer();
  assert.deepEqual(t.calls, []);
  assert.deepEqual(t.played, ["a", "b"]);
});

test("reports with no turn playing are ignored", () => {
  const t = setup();
  t.director.report({ source: "karaoke-player", type: "score", score: 3 });
  t.director.report({ source: "karaoke-player", type: "ended", score: 3 });
  assert.deepEqual(t.scores, []);
  assert.equal(t.timers.length, 0);
});

test("trouble with the queue is shown, and gone when it works again", async () => {
  const t = setup([turn("a", "singing")]);
  t.breakQueue(new QueueUnavailable("x"));
  await t.director.refresh();
  assert.deepEqual(t.problems, ["The shared queue needs the catalog database."]);
  t.breakQueue(new Error("down"));
  await t.director.refresh();
  assert.equal(t.problems.at(-1), "down");
  t.breakQueue(null);
  await t.director.refresh();
  assert.equal(t.problems.at(-1), null);
  assert.deepEqual(t.played, ["a"], "a turn is not restarted by the trouble");
});

test("when the TV cannot move on, it says so", async () => {
  const queue = { list: async () => ({ version: 1, turns: [turn("a", "singing")] }), next: async () => Promise.reject(new Error("no way")), subscribe: () => () => {} } as unknown as QueueClient;
  const problems: (string | null)[] = [];
  let fire: () => void = () => {};
  const director = createDirector({ queue, screen: { clear() {}, handover() {}, show() {}, play() {}, score() {}, scoreboard() {}, problem: (x) => void problems.push(x) }, scores: { night: async () => [], song: async () => [] }, saveResult: async () => {}, setTimer: (fn, ms) => ms === RESULTS_MS && (fire = fn) });
  await director.refresh();
  director.report({ source: "karaoke-player", type: "ended", score: 1 });
  fire();
  await tick();
  assert.equal(problems.at(-1), "no way");
});

test("following the queue: refresh now and on every event, and stop when told", async () => {
  const t = setup([turn("a", "singing")]);
  const stop = t.director.start();
  await tick();
  assert.deepEqual(t.played, ["a"]);
  t.set([turn("b", "singing")]);
  t.event();
  t.event(); // a burst: the refreshes do not overlap
  await tick();
  assert.deepEqual(t.played, ["a", "b"]);
  stop();
  assert.equal(t.stopped(), 1);
});

const QR = '<svg viewBox="0 0 33 33"><path d="M0 0"/></svg>';

test("the remote's link is the address and QR code the server serves phones", async () => {
  const served = fetchStub((url) => (url === "http://localhost:8080/api/v1/phone/remote" ? reply({ url: "https://192.0.2.20:8443/remote.html", https: true, qr_svg: QR }) : reply({}, { status: 404 })));
  assert.deepEqual(await remoteLink({ fetchImpl: served, origin: "http://localhost:8080" }), { url: "https://192.0.2.20:8443/remote.html", https: true, qrSvg: QR });
});

test("the remote's link falls back to this page's own address, with no QR code and no claim of https", async () => {
  const failing = [
    fetchStub(() => reply({}, { status: 500 })),
    async (): Promise<Response> => Promise.reject(new Error("offline")),
    fetchStub(() => reply({ url: 42 })),
  ];
  for (const fetchImpl of failing) {
    assert.deepEqual(await remoteLink({ fetchImpl, origin: "http://tv.test" }), { url: "http://tv.test/remote.html", https: false, qrSvg: "" });
  }
  assert.equal((await remoteLink({ fetchImpl: failing[0]!, origin: "https://tv.test" })).https, true);
});

test("a duet's second result is saved with the turn's, even when only the second voice sang", async () => {
  const seen: unknown[][] = [];
  const director = createDirector({ queue: { list: async () => ({ version: 1, turns: [turn("a", "singing")] }) } as unknown as QueueClient, screen: { clear() {}, handover() {}, show() {}, play() {}, score() {}, scoreboard() {}, problem() {} }, scores: { night: async () => [], song: async () => [] }, saveResult: async (...result) => void seen.push(result), setTimer: () => 0 });
  await director.refresh();
  const second = { name: "Bo", score: 35, details: {} };
  director.report({ source: "karaoke-player", type: "ended", score: 0, second });
  assert.deepEqual(seen, [["a", 0, {}, second]]);
});
