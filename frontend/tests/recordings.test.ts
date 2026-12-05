import { test } from "node:test";
import assert from "node:assert/strict";
import { aRecording, fetchStub, must, reply } from "./helpers.ts";
import { createRecorder, deleteRecording, myRecordings, pickMimeType, playTogether, recordingUrl, uploadRecording, uploadTurnVideo } from "../js/recordings.js";

class FakeRecorder {
  static isTypeSupported = (t: string): boolean => t === "audio/webm" || t === "video/mp4";
  stream: unknown;
  options: { mimeType?: string } | undefined;
  mimeType: string;
  started = false;
  ondataavailable: (event: { data: Blob }) => void = () => {};
  onstop: () => void = () => {};
  constructor(stream: unknown, options?: { mimeType?: string }) {
    this.stream = stream;
    this.options = options;
    this.mimeType = options?.mimeType ?? "";
  }
  start(): void {
    this.started = true;
    this.ondataavailable({ data: new Blob(["ab"]) });
    this.ondataavailable({ data: new Blob(["cd"]) });
  }
  stop(): void {
    this.onstop();
  }
}
const RecorderImpl = FakeRecorder as unknown as typeof MediaRecorder;

test("picks the first type the browser can record", () => {
  assert.equal(pickMimeType(false, FakeRecorder.isTypeSupported), "audio/webm");
  assert.equal(pickMimeType(true, FakeRecorder.isTypeSupported), "video/mp4");
  assert.equal(pickMimeType(true, () => false), "");
});

test("a take is the chunks together, with its start offset from the backing", async () => {
  let t = 1500;
  const rec = createRecorder({ id: "synthetic stream" } as unknown as MediaStream, { backingStartedAt: 1000, RecorderImpl, now: () => t });
  rec.start();
  const { blob, offsetMs } = await rec.stop();
  assert.equal(offsetMs, 500);
  assert.equal(await blob.text(), "abcd");
  assert.equal(blob.type, "audio/webm");
});

test("upload, list and delete use the signed-in cookie", async () => {
  const calls: [string, RequestInit | undefined][] = [];
  const ok = fetchStub((url, init) => (calls.push([url, init]), reply({ recordings: [{ recording_id: "r1" }] })));
  const blob = new Blob(["x"], { type: "video/webm" });
  await uploadRecording("s1", blob, { video: true, offsetMs: 40, fetchImpl: ok });
  assert.equal(calls[0]?.[0], "/api/v1/recordings?song_id=s1&kind=video&offset_ms=40");
  assert.equal((calls[0]?.[1]?.headers as Record<string, string>)["Content-Type"], "video/webm");
  assert.deepEqual(await myRecordings("s1", { fetchImpl: ok }), [{ recording_id: "r1" }]);
  assert.equal(calls[1]?.[0], "/api/v1/me/recordings?song_id=s1");
  await deleteRecording("r1", { fetchImpl: ok });
  assert.equal(calls[2]?.[1]?.method, "DELETE");
  assert.equal(recordingUrl("r1"), "/api/v1/recordings/r1");
  await assert.rejects(uploadRecording("s1", blob, { fetchImpl: fetchStub(() => reply({}, { status: 401 })) }), /401/);
  assert.deepEqual(await myRecordings(undefined, { fetchImpl: fetchStub(() => reply({}, { status: 500 })) }), []);
});

test("the TV sends a turn's video to the turn, not to whoever is signed in on it", async () => {
  const calls: [string, RequestInit | undefined][] = [];
  const ok = fetchStub((url, init) => (calls.push([url, init]), reply({ saved: true }, { status: 201 })));
  const blob = new Blob(["x"], { type: "video/webm;codecs=vp8" });
  await uploadTurnVideo("e 1", blob, { offsetMs: 40, fetchImpl: ok });
  assert.equal(calls[0]?.[0], "/api/v1/queue/e%201/recording?offset_ms=40");
  assert.equal(calls[0]?.[1]?.method, "POST");
  assert.equal((calls[0]?.[1]?.headers as Record<string, string>)["Content-Type"], "video/webm;codecs=vp8");
  assert.equal(calls[0]?.[1]?.body, blob);
  await assert.rejects(uploadTurnVideo("e1", blob, { fetchImpl: fetchStub(() => reply({}, { status: 409 })) }), /409/);
});

class Media {
  currentTime = 0;
  plays = 0;
  paused = 0;
  async play(): Promise<void> {
    this.plays++;
  }
  pause(): void {
    this.paused++;
  }
  get element(): HTMLMediaElement {
    return this as unknown as HTMLMediaElement;
  }
}
const media = (): Media => new Media();

test("the take starts after its offset, and at once when the backing is already past it", async () => {
  const take = media(), backing = media();
  const timers: [() => void, number][] = [];
  const player = playTogether(take.element, backing.element, 2000, {
    setTimer: ((fn: () => void, ms: number) => (timers.push([fn, ms]), 1)) as unknown as typeof setTimeout,
    clearTimer: (() => {}) as typeof clearTimeout,
  });
  await player.play();
  assert.equal(backing.plays, 1);
  assert.equal(take.plays, 0);
  assert.equal(timers[0]?.[1], 2000);
  must(timers[0])[0]();
  assert.equal(take.plays, 1);

  const take2 = media(), backing2 = media();
  const p2 = playTogether(take2.element, backing2.element, 2000);
  p2.seek(5);
  assert.equal(take2.currentTime, 3);
  await p2.play();
  assert.equal(take2.plays, 1);
  p2.pause();
  assert.deepEqual([take2.paused, backing2.paused], [1, 1]);
});

import { createTakeKeeper } from "../js/recordings.js";

test("a take is kept from the top of a run and saved at the end, only for a signed-in player", async () => {
  const stream = { getVideoTracks: () => [1] } as unknown as MediaStream;
  const uploads: [string, { video?: boolean }][] = [];
  const upload: typeof uploadRecording = async (id, _blob, opts) => (uploads.push([id, { ...(opts?.video !== undefined ? { video: opts.video } : {}) }]), aRecording({ recording_id: "r" }));
  let user: { player_id: string } | null = null;
  const keeper = createTakeKeeper("s1", () => user !== null, { RecorderImpl, upload, now: () => 5000 });
  keeper.setStream(stream);
  keeper.begin(0);
  assert.equal(await keeper.finish(), null, "nobody signed in: nothing recorded");
  user = { player_id: "p" };
  keeper.begin(30); // resumed mid-song: not a run from the top
  assert.equal(await keeper.finish(), null);
  keeper.begin(0.2);
  assert.deepEqual(await keeper.finish(), aRecording({ recording_id: "r" }));
  assert.equal(uploads[0]?.[1].video, true);
  assert.equal(uploads[0]?.[0], "s1");
  keeper.begin(0);
  keeper.discard();
  assert.equal(await keeper.finish(), null);
  assert.equal(uploads.length, 1);
});

test("the list can be narrowed to one kind, alone or with a song", async () => {
  const urls: string[] = [];
  const ok = fetchStub((url) => (urls.push(url), reply({ recordings: [] })));
  await myRecordings(undefined, { kind: "video", fetchImpl: ok });
  await myRecordings("s1", { kind: "audio", fetchImpl: ok });
  await myRecordings(undefined, { fetchImpl: ok });
  assert.deepEqual(urls, ["/api/v1/me/recordings?kind=video", "/api/v1/me/recordings?song_id=s1&kind=audio", "/api/v1/me/recordings"]);
});
