// The phone's video reaches the TV page and nothing else: the player's own code (the microphone, the take recorder) is
// handed audio only, and the video is published to the TV, and withdrawn when it stops.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream, fakeTrack, streamOf } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { setupPhoneBox } from "../js/phone-box.js";

const page = installPage(["phone", "phone-status", "phone-video", "phone-qr", "phone-link", "phone-box", "status"], { phone: "button", "phone-video": "video" });
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("location", { origin: "https://game.test", search: "" });
setGlobal("fetch", fetchStub(() => reply({ room: "r1", player_token: "tk", join_url: "https://game.test/phone.html#room=r1&token=pt", qr_svg: "<svg/>" })));

const handed: MediaStream[] = [];
const published: (MediaStream | null)[] = [];
setupPhoneBox((stream) => void handed.push(stream), { publishVideo: (stream) => void published.push(stream), makeStream: streamOf });

await page.el("phone").fire("click");
const socket = FakeSocket.last;
const arrive = async (stream: MediaStream): Promise<void> => {
  socket.receive({ type: "offer", description: { type: "offer", sdp: "x" } });
  await settle();
  FakePc.last.ontrack?.({ streams: [stream] });
};

test("the player's code is handed the phone's audio only, while the video goes to the TV", async () => {
  const phone = fakeStream(["audio", "video"]);
  await arrive(phone);
  assert.equal(handed.length, 1);
  assert.notEqual(handed[0], phone);
  assert.equal(handed[0]?.getVideoTracks().length, 0, "nothing the app records can carry video");
  assert.deepEqual(handed[0]?.getAudioTracks(), phone.getAudioTracks());
  assert.equal(published.at(-1), phone);
  assert.equal(page.el("phone-video").hidden, true, "the TV shows it: the player's own small preview stays out of the way");
});

test("a second track of the same stream does not restart the microphone", async () => {
  const phone = fakeStream(["audio"]);
  await arrive(phone);
  const count = handed.length;
  FakePc.last.ontrack?.({ streams: [phone] }); // the video's own track event
  assert.equal(handed.length, count);
});

test("the camera switched on mid-song is published, and withdrawn when switched off", async () => {
  const phone = fakeStream(["audio"]);
  await arrive(phone);
  assert.equal(published.at(-1), null, "audio only: no video for the TV");
  const camera = fakeTrack("video");
  phone.addTrack(camera);
  phone.emit("addtrack");
  assert.equal(published.at(-1), phone);
  phone.removeTrack(camera);
  phone.emit("removetrack");
  assert.equal(published.at(-1), null);
});

test("when the phone leaves, the TV's video is withdrawn", async () => {
  const phone = fakeStream(["audio", "video"]);
  await arrive(phone);
  assert.equal(published.at(-1), phone);
  socket.receive({ type: "peer", state: "left" });
  assert.equal(published.at(-1), null);
});
