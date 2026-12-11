// The phone changes microphones mid-song: the new one takes the old one's place in the call, without a new offer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fakeImpls, FakePc, FakeSocket, fakeStream, fakeTrack } from "./fake-rtc.ts";
import { joinAsPhone } from "../js/phone.js";

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const offers = (socket: FakeSocket) => socket.sent.filter((m) => (m as { type: string }).type === "offer").length;

/** A stream holding one track, as getUserMedia gives it. */
const one = (track: MediaStreamTrack | undefined) => ({ getAudioTracks: () => [track], getTracks: () => [track] }) as unknown as MediaStream;

/** A phone in a room, whose next getUserMedia calls give the queued tracks. */
async function joined() {
  const mic = fakeStream(["audio"]);
  const [first] = mic.getAudioTracks();
  const next: ReturnType<typeof fakeTrack>[] = [];
  const asked: MediaStreamConstraints[] = [];
  const mediaDevices = {
    getUserMedia: async (c: MediaStreamConstraints) => {
      asked.push(c);
      return asked.length === 1 ? mic : one(next.shift());
    },
  } as unknown as MediaDevices;
  const phone = await joinAsPhone({ room: "r", token: "t", origin: "https://x", mediaDevices, onState: () => {}, ...fakeImpls });
  return { phone, mic, first, next, asked, socket: FakeSocket.last };
}

test("another microphone takes the old one's place in the call, and the old one is stopped", async () => {
  const { phone, mic, first, next, asked, socket } = await joined();
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  const clip = fakeTrack("audio");
  next.push(clip);
  await phone.setMicrophone("clip");
  assert.deepEqual(asked[1], { audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, deviceId: { exact: "clip" } }, video: false });
  assert.deepEqual(mic.getAudioTracks(), [clip]);
  assert.deepEqual(FakePc.last.senders.map((s) => s.track), [clip]);
  assert.equal((first as ReturnType<typeof fakeTrack>).stops, 1);
  assert.equal(offers(socket), 1);
});

test("one chosen before the player is there goes out with the first offer", async () => {
  const { phone, next, socket } = await joined();
  const clip = fakeTrack("audio");
  next.push(clip);
  await phone.setMicrophone("clip");
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  assert.deepEqual(FakePc.last.senders.map((s) => s.track), [clip]);
});

test("a microphone that arrives after the phone has left is stopped", async () => {
  const { phone, next } = await joined();
  const late = fakeTrack("audio");
  next.push(late);
  const switching = phone.setMicrophone("clip");
  phone.stop();
  await switching;
  assert.equal(late.stops, 1);
});

test("a microphone taken back after the page was in the background is still the one chosen", async () => {
  const { phone, first, next, asked, socket } = await joined();
  const clip = fakeTrack("audio");
  next.push(clip, fakeTrack("audio"));
  await phone.setMicrophone("clip");
  Object.assign(clip, { readyState: "ended" });
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  assert.deepEqual(asked[2], { audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, deviceId: { ideal: "clip" } }, video: false });
  assert.notEqual(FakePc.last.senders[0]?.track, first);
});
