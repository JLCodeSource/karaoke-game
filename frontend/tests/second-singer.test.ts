// The second singer is heard and scored beside the first.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createSecondSinger, type SecondSingerOptions, type SingerFeed } from "../js/second-singer.js";
import { fakeStream } from "./fake-rtc.ts";

const notes = [{ pitch: 60, start: 1, duration: 1 }];

function rig() {
  const heard: ((midi: number) => void)[] = [];
  const stopped: number[] = [];
  const clock = { time: 0, playing: true };
  const options: SecondSingerOptions = {
    latency: () => 0,
    songTime: () => clock.time,
    playing: () => clock.playing,
    listen: async (onFrame) => {
      const n = heard.push((midi) => onFrame({ midi, hz: 440, clarity: 1, rms: 0.2, contextTime: 0 }));
      return { windowDelay: 0.1, stop: async () => void stopped.push(n) };
    },
  };
  const singer = createSecondSinger(notes, options);
  /** Their phone reports the note from 1 s to 2 s of the song, as late as the capture and the network make it. */
  const sing = (midi: number): void => {
    for (let t = 1; t <= 2; t += 0.05) {
      clock.time = t + 0.1 + 0.2;
      heard.at(-1)?.(midi);
    }
  };
  return { singer, heard, stopped, clock, sing };
}
const feed = (name: string): SingerFeed => ({ name, audio: fakeStream(["audio"]) as unknown as MediaStream, delay: 0.2, join: "" });

test("their pitch is scored with the capture and network delay taken off, and starts over with the song", async () => {
  const { singer, sing } = rig();
  assert.equal(singer.track(), null);
  await singer.take(feed("Bo"));
  sing(60);
  assert.equal(singer.track()?.name, "Bo");
  assert.ok((singer.track()?.result().summary.score ?? 0) > 90);
  singer.reset();
  assert.equal(singer.track()?.name, "Bo");
  assert.equal(singer.track()?.voiced(), false);
});

test("nothing is counted while the song is paused", async () => {
  const { singer, clock, sing } = rig();
  await singer.take(feed("Bo"));
  clock.playing = false;
  sing(60);
  assert.equal(singer.track()?.voiced(), false);
});

test("a new singer or none replaces the last, whose capture stops", async () => {
  const { singer, stopped } = rig();
  await singer.take(feed("Bo"));
  await singer.take(feed("Cy"));
  assert.equal(singer.track()?.name, "Cy");
  assert.deepEqual(stopped, [1]);
  await singer.take(null);
  assert.equal(singer.track(), null);
  assert.deepEqual(stopped, [1, 2]);
});

test("when a later hand-over overtakes a slow one, only the later singer is listened to", async () => {
  const { singer, heard, stopped } = rig();
  await Promise.all([singer.take(feed("Bo")), singer.take(feed("Cy"))]);
  assert.equal(singer.track()?.name, "Cy");
  assert.equal(heard.length - stopped.length, 1, "no capture is left running but the later singer's");
});

test("the same singer saying how they joined keeps their capture and their score", async () => {
  const { singer, stopped, sing } = rig();
  const bo = feed("Bo");
  await singer.take(bo);
  sing(60);
  const score = singer.track()?.result().summary.score;
  await singer.take({ ...bo, join: "duet" });
  assert.equal(singer.join(), "duet");
  assert.deepEqual(stopped, [], "the capture goes on");
  assert.equal(singer.track()?.result().summary.score, score, "and so does the score");
});
