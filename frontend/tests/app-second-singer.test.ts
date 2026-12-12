// On the TV a second singer, handed over by the TV page, is drawn and scored beside the first.
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { FakeWorkletNode } from "./fake-audio.ts";
import { fakeStream } from "./fake-rtc.ts";
import { installTvPlayer } from "./player-page.ts";
import type { SingerFeed } from "../js/second-singer.js";

const player = installTvPlayer();
const { page } = player;
let second: ((feed: SingerFeed | null) => void) | undefined;
type Report = { type: string; second?: { name: string; score: number; details: object } };
const reports: Report[] = [];
(globalThis as unknown as { window: { parent: object } }).window.parent = {
  postMessage: (report: Report) => void reports.push(report),
  karaokeTvPhoneRoom: {
    get: () => null,
    set: () => {},
    handover: () => false,
    code: () => ({ show: false, fresh: false }),
    onCode: () => {},
    joined: () => {},
    health: () => {},
    link: async (request: { onSecond?: (feed: SingerFeed | null) => void }) => {
      second = request.onSecond;
      return { room: { room: "r1", playerToken: "t", joinUrl: "u", qrSvg: "<svg/>" }, joinUrl: "u", qrSvg: "<svg/>", networkDelay: async () => 0, recordingState: () => {}, stop: () => {} };
    },
  },
};
await import("../js/app.js");
await settle();
const audio = page.el("audio");

/** The second singer's phone reports the melody as the song goes by. */
async function sing(): Promise<void> {
  await audio.fire("play");
  for (let t = 1; t < 7.5; t += 0.05) {
    audio.currentTime = t;
    FakeWorkletNode.pitch.hear([60, 64, 67, 72, 62, 65][Math.floor(t - 1)] ?? null);
    player.frame();
  }
}

test("their score shows while they sing, and in the results", async () => {
  assert.ok(second, "the player asks its link for the second singer");
  second({ name: "Bo", audio: fakeStream(["audio"]) as unknown as MediaStream, delay: 0, join: "" });
  await settle();
  await sing();
  assert.equal(page.el("second-score").hidden, false);
  assert.match(page.el("second-score").textContent, /^Bo \d+$/);
  assert.ok(player.canvasCalls.includes("stroke"), "their line is on the roll");
  audio.paused = true;
  await audio.fire("ended");
  assert.equal(page.el("results").hidden, false);
  assert.match(page.el("second-result").textContent, /^Bo: [1-9]\d*$/);
  const ended = reports.findLast((report) => report.type === "ended");
  assert.deepEqual([ended?.second?.name, `Bo: ${ended?.second?.score}`], ["Bo", page.el("second-result").textContent], "the TV page is told what Bo scored, to save");
  assert.ok(ended?.second?.details, "with its counts");
});

test("a second voice that joined as a duet ends in one performance's score; one that joined to compete, in a head-to-head", async () => {
  for (const [join, line] of [["duet", /^.+ & Bo, a duet: \d+$/], ["compete", /^(.+ beats Bo, \d+ to \d+|Bo beats .+, \d+ to \d+|.+ and Bo tie at \d+)$/]] as const) {
    second?.({ name: "Bo", audio: fakeStream(["audio"]) as unknown as MediaStream, delay: 0, join });
    await settle();
    audio.paused = false;
    await sing();
    audio.paused = true;
    await audio.fire("ended");
    assert.match(page.el("second-result").textContent, line, join);
    assert.match(page.el("second-score").textContent, join === "duet" ? /^Bo \d+ \(duet\)$/ : /^Bo \d+ \(competing\)$/, "the TV says how they joined");
  }
});

test("with the second singer gone, their score goes too", async () => {
  second?.(null);
  await settle();
  player.frame();
  await audio.fire("play");
  player.frame();
  assert.equal(page.el("second-score").hidden, true);
});
