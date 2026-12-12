// Between turns the party screen says who is next and waits, a little, for their microphone: what the TV decides.
import { test } from "node:test";
import assert from "node:assert/strict";
import type { QueueClient, Turn } from "../js/queue.js";
import { HANDOVER_READY_SECONDS, HANDOVER_SECONDS, createDirector, type HandoverView, type TvScreen } from "../js/tv.js";

const turn = (entry_id: string, status: Turn["status"], singers = ["Ann"]): Turn => ({ entry_id, song_id: `s-${entry_id}`, title: `Song ${entry_id}`, artist: "The Placeholders", singers, status, has_account: false });

function setup(turns: Turn[], handoverSeconds = HANDOVER_SECONDS) {
  let list = turns;
  const log: string[] = [];
  const views: (HandoverView | null)[] = [];
  const screen: TvScreen = {
    clear: (next) => void log.push(`clear ${next?.entry_id ?? "-"}`),
    show: (view) => void log.push(`heading ${view.now?.singers?.join("+") ?? "-"}`),
    handover: (view) => {
      views.push(view);
      if (view && log.at(-1) !== "handover") log.push("handover");
    },
    play: (next) => void log.push(`play ${next?.entry_id ?? "-"}`),
    score() {},
    scoreboard() {},
    problem() {},
  };
  const timers = new Map<number, () => void>();
  let ids = 0;
  const director = createDirector({
    queue: { list: async () => ({ version: 1, turns: list }) } as unknown as QueueClient,
    screen,
    scores: { night: async () => [], song: async () => [] },
    saveResult: async () => {},
    handoverSeconds,
    setTimer: (fn) => (timers.set(++ids, fn), ids),
    clearTimer: (id) => void timers.delete(id as number),
  });
  return {
    director,
    log,
    view: () => views.at(-1) ?? null,
    /** `n` seconds pass. */
    pass(n: number): void {
      for (let i = 0; i < n; i++) {
        const due = [...timers.values()];
        timers.clear();
        due.forEach((fn) => fn());
      }
    },
    async queue(next: Turn[]): Promise<void> {
      list = next;
      await director.refresh();
    },
  };
}

test("a new turn empties the stage, then names the singer, then shows the hand-over", async () => {
  const t = setup([turn("a", "singing")]);
  await t.director.refresh();
  assert.deepEqual(t.log, ["clear a", "heading Ann", "handover"]);
  assert.deepEqual(t.view(), { who: "Ann", title: "Song a", artist: "The Placeholders", mic: "Ann, tap Start microphone on your phone", ready: false, count: 10 });
});

test("with no microphone the song starts after the whole countdown", async () => {
  const t = setup([turn("a", "singing")]);
  await t.director.refresh();
  t.pass(HANDOVER_SECONDS - 1);
  assert.equal(t.view()?.count, 1);
  assert.equal(t.log.includes("play a"), false);
  t.pass(1);
  assert.equal(t.view(), null);
  assert.equal(t.log.at(-1), "play a");
});

test("the singer's microphone cuts the countdown short", async () => {
  const t = setup([turn("a", "singing")]);
  await t.director.refresh();
  t.pass(4);
  t.director.mics(1);
  assert.equal(t.view()?.mic, "Microphone ready");
  assert.equal(t.view()?.ready, true);
  assert.equal(t.view()?.count, HANDOVER_READY_SECONDS);
  t.pass(HANDOVER_READY_SECONDS);
  assert.equal(t.log.at(-1), "play a");
});

test("a duet counts its microphones, and waits for both before hurrying", async () => {
  const t = setup([turn("a", "singing", ["Ann", "Bob"])]);
  await t.director.refresh();
  assert.equal(t.view()?.who, "Ann and Bob");
  t.director.mics(1);
  assert.equal(t.view()?.mic, "1 of 2 microphones ready");
  assert.equal(t.view()?.count, HANDOVER_SECONDS);
  t.director.mics(2);
  assert.equal(t.view()?.mic, "Microphone ready");
  assert.equal(t.view()?.count, HANDOVER_READY_SECONDS);
});

test("a skip during the hand-over moves to the next turn's hand-over", async () => {
  const t = setup([turn("a", "singing")]);
  await t.director.refresh();
  t.pass(8);
  await t.queue([turn("b", "singing", ["Cat"])]);
  assert.equal(t.view()?.who, "Cat");
  assert.equal(t.view()?.count, HANDOVER_SECONDS);
  t.pass(2);
  assert.equal(t.log.filter((line) => line.startsWith("play")).length, 0);
});

test("a queue event for the same turn leaves the countdown running, with the singers it names now", async () => {
  const t = setup([turn("a", "singing")]);
  await t.director.refresh();
  t.pass(3);
  await t.queue([turn("a", "singing", ["Ann", "Bob"])]);
  assert.equal(t.view()?.who, "Ann and Bob");
  assert.equal(t.view()?.count, 7);
});

test("the host starts at once, and a song already playing is not started again", async () => {
  const t = setup([turn("a", "singing")]);
  await t.director.refresh();
  t.director.startNow();
  t.director.startNow();
  assert.deepEqual(t.log.filter((line) => line.startsWith("play")), ["play a"]);
});

test("a restarted hand-over counts from the top", async () => {
  const t = setup([turn("a", "singing")]);
  await t.director.refresh();
  t.pass(6);
  t.director.restart();
  assert.equal(t.view()?.count, HANDOVER_SECONDS);
});

test("when the queue empties the hand-over goes and nothing starts", async () => {
  const t = setup([turn("a", "singing")]);
  await t.director.refresh();
  await t.queue([]);
  assert.equal(t.view(), null);
  t.pass(HANDOVER_SECONDS);
  assert.equal(t.log.filter((line) => line.startsWith("play")).join(), "play -");
});

test("a one-second hand-over never hurries past itself", async () => {
  const t = setup([turn("a", "singing")], 1);
  await t.director.refresh();
  t.director.mics(1);
  assert.equal(t.view()?.count, 1);
  t.pass(1);
  assert.equal(t.log.at(-1), "play a");
});
