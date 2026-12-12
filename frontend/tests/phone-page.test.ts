import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeWakeLock, installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream, fakeTrack } from "./fake-rtc.ts";

const ids = ["status", "start-box", "start-mic", "camera-box", "camera-toggle", "camera-flip", "camera-note", "record-box", "record-toggle", "record-overlay", "record-badge", "record-note", "stop", "preview", "level", "wake-note", "wake-video", "disconnect", "home-link", "join-box", "join-duet", "join-compete"];
const page = installPage(ids, { preview: "video", "wake-video": "video", "record-overlay": "input", disconnect: "button" });
for (const id of ["record-box", "record-badge", "record-note"]) page.el(id).hidden = true;
page.el("record-overlay").checked = false;
page.el("level").append(page.document.createElement("div"));
let getUserMedia: (constraints: unknown) => Promise<unknown> = async () => fakeStream();
setGlobal("location", { hash: "#room=r1&token=t1", origin: "https://game.test" });
const wakeLock = new FakeWakeLock();
const nav: { mediaDevices: unknown; wakeLock?: FakeWakeLock } = { mediaDevices: { getUserMedia: (c: unknown) => getUserMedia(c) }, wakeLock };
setGlobal("navigator", nav);

// the level meter: an audio context whose analyser hears a constant level, and frames run by hand
let level = 0.1;
const contexts: { closed: boolean }[] = [];
setGlobal("AudioContext", class {
  closed = false;
  constructor() {
    contexts.push(this);
  }
  createAnalyser() {
    return { fftSize: 4, getFloatTimeDomainData: (a: Float32Array) => a.fill(level) };
  }
  createMediaStreamSource() {
    return { connect() {} };
  }
  close() {
    this.closed = true;
  }
});
let frames: (() => void)[] = [];
setGlobal("requestAnimationFrame", (fn: () => void) => void frames.push(fn));
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);

await import("../js/phone-page.js");

/** The player joins the phone's room and the call connects. */
async function playerJoins(): Promise<void> {
  FakeSocket.last.receive({ type: "peer", state: "joined" });
  await settle();
  FakePc.last.connect();
}

test("opened from its link, the page asks for the one tap it needs, not for the QR code it came from (design audit F1)", () => {
  assert.equal(page.el("status").textContent, "Tap Start microphone to sing through this phone.");
  assert.equal(page.el("status").dataset["state"], "ready");
});

test("the singer can tell at a glance where the phone stands: the status carries its state, and the level is a meter", async () => {
  getUserMedia = async () => fakeStream(["audio"]);
  level = 0.1;
  await page.el("start-mic").fire("click");
  await settle();
  assert.equal(page.el("status").dataset["state"], "waiting");
  assert.equal(page.el("level").attributes["aria-valuenow"], "40");
  level = 1;
  frames.shift()?.();
  assert.equal(page.el("level").attributes["aria-valuenow"], "100");
  await playerJoins();
  assert.equal(page.el("status").dataset["state"], "connected");
  await page.el("stop").fire("click");
  assert.equal(page.el("status").dataset["state"], "stopped");
  frames.shift()?.();
  level = 0.1; // as the tests after this one expect it
});

test("tapping Start microphone joins the room, shows a level bar, and Stop leaves again", async () => {
  const stream = fakeStream(["audio"]);
  const asked: unknown[] = [];
  getUserMedia = async (c) => (asked.push(c), stream);
  await page.el("stop").fire("click"); // nothing joined yet: still fine
  assert.equal(page.el("status").textContent, "Stopped.");
  page.el("stop").hidden = false;
  assert.equal(page.el("start-box").hidden, false);
  await page.el("start-mic").fire("click");
  await settle();
  assert.deepEqual(asked[0], { audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false }, video: false });
  assert.match(FakeSocket.last.url, /role=phone&token=t1$/);
  assert.equal(page.el("status").textContent, "Connecting to the player...");
  assert.equal(page.el("start-box").hidden, true);
  assert.equal(page.el("stop").hidden, false);
  assert.equal(page.el("level").hidden, false);
  assert.equal(page.el("level").firstElementChild?.style.width, "40.00000059604645%");
  level = 1;
  frames.shift()?.();
  assert.equal(page.el("level").firstElementChild?.style.width, "100%");

  await playerJoins();
  assert.equal(page.el("status").textContent, "Connected: your voice is going to the player. Keep this page open.");
  FakeSocket.last.close();
  FakeSocket.last.onclose?.({ code: 4401 });
  assert.equal(page.el("status").textContent, "This link has expired. Scan the QR code on the player again.");

  await page.el("stop").fire("click");
  assert.equal(FakeSocket.last.closed, true);
  assert.equal(stream.stopped, 1);
  assert.equal(page.el("stop").hidden, true);
  assert.equal(page.el("level").hidden, true);
  assert.equal(page.el("status").textContent, "Stopped.");
  assert.equal(page.el("start-box").hidden, false);
  frames.shift()?.(); // the meter notices it is hidden and lets its audio context go
  assert.equal(contexts.at(-1)?.closed, true);
});

test("the camera is off when the phone joins; the singer turns it on, flips it and turns it off, with a preview while it is on", async () => {
  const stream = fakeStream(["audio"]);
  const asked: { video: unknown }[] = [];
  getUserMedia = async (c) => {
    asked.push(c as { video: unknown });
    return (c as { audio: unknown }).audio ? stream : ({ getVideoTracks: () => [fakeTrack("video")] } as unknown as MediaStream);
  };
  await page.el("stop").fire("click");
  await page.el("start-mic").fire("click");
  await settle();
  assert.deepEqual(asked.map((c) => c.video), [false]);
  assert.equal(page.el("camera-box").hidden, false);
  assert.equal(page.el("camera-toggle").textContent, "Turn camera on");
  assert.equal(page.el("camera-flip").textContent, "Use back camera");
  assert.equal(page.el("preview").hidden, true);

  await page.el("camera-toggle").fire("click");
  await settle();
  assert.deepEqual(asked[1]?.video, { facingMode: { ideal: "user" }, width: { ideal: 640 } });
  assert.equal(page.el("camera-toggle").textContent, "Turn camera off");
  assert.equal(page.el("preview").srcObject, stream);
  assert.equal(page.el("preview").hidden, false);
  assert.equal(page.el("preview").played, 1);

  await page.el("camera-flip").fire("click");
  await settle();
  assert.deepEqual((asked[2]?.video as { facingMode: unknown }).facingMode, { ideal: "environment" });
  assert.equal(page.el("camera-flip").textContent, "Use front camera");

  await page.el("camera-toggle").fire("click");
  await settle();
  assert.equal(page.el("camera-toggle").textContent, "Turn camera on");
  assert.equal(page.el("preview").hidden, true);
  assert.equal(page.el("preview").srcObject, null);
  await page.el("camera-flip").fire("click"); // flipping while it is off only chooses the camera for next time
  assert.equal(asked.length, 3);
  assert.equal(page.el("camera-flip").textContent, "Use back camera");
  await page.el("camera-toggle").fire("click");
  await settle();
  assert.deepEqual((asked[3]?.video as { facingMode: unknown }).facingMode, { ideal: "user" });
  await page.el("stop").fire("click");
  assert.equal(page.el("camera-box").hidden, true);
  assert.equal(page.el("preview").hidden, true);
});

test("a camera that cannot start is explained, and the microphone carries on", async () => {
  const stream = fakeStream(["audio"]);
  getUserMedia = async (c) => {
    if ((c as { audio: unknown }).audio) return stream;
    throw new Error("Permission denied");
  };
  await page.el("stop").fire("click");
  await page.el("start-mic").fire("click");
  await settle();
  await page.el("camera-toggle").fire("click");
  await settle();
  assert.equal(page.el("camera-note").textContent, "Could not start the camera: Permission denied");
  assert.equal(page.el("camera-note").hidden, false);
  assert.equal(page.el("camera-toggle").textContent, "Turn camera on");
  assert.equal(page.el("preview").hidden, true);
  assert.equal(page.el("stop").hidden, false, "still connected");
  getUserMedia = async (c) => ((c as { audio: unknown }).audio ? stream : ({ getVideoTracks: () => [fakeTrack("video")] } as unknown as MediaStream));
  await page.el("camera-toggle").fire("click");
  await settle();
  assert.equal(page.el("camera-note").hidden, true, "the note goes when the camera works");
  await page.el("stop").fire("click");
});

test("a refused microphone shows the reason and brings the start buttons back", async () => {
  getUserMedia = async () => { throw new Error("Permission denied"); };
  await page.el("start-mic").fire("click");
  assert.equal(page.el("status").textContent, "Could not use the microphone: Permission denied");
  assert.equal(page.el("start-box").hidden, false);
  getUserMedia = () => Promise.reject("nope");
  await page.el("start-mic").fire("click");
  assert.equal(page.el("status").textContent, "Could not use the microphone: nope");
});

/** Join as the microphone, as a tap on Start microphone does. */
async function startMic(): Promise<void> {
  await page.el("stop").fire("click"); // the earlier tests left their sessions running
  wakeLock.requests = [];
  getUserMedia = async () => fakeStream(["audio"]);
  await page.el("start-mic").fire("click");
  await settle();
}

test("joining keeps the screen awake, and Stop lets it go", async () => {
  wakeLock.sentinels = [];
  await startMic();
  assert.deepEqual(wakeLock.requests, ["screen"]);
  assert.equal(wakeLock.held, 1);
  await page.el("stop").fire("click");
  await settle();
  assert.equal(wakeLock.held, 0);
});

test("a phone released for the next singer stops its microphone and screen lock, and says the turn is over", async () => {
  await page.el("stop").fire("click"); // the earlier tests left their sessions running
  wakeLock.sentinels = [];
  const mic = fakeStream(["audio"]);
  getUserMedia = async () => mic;
  await page.el("start-mic").fire("click");
  await settle();
  assert.equal(page.el("camera-box").hidden, false);
  assert.equal(wakeLock.held, 1);
  FakeSocket.last.onclose?.({ code: 4410 });
  await settle();
  assert.equal(page.el("status").textContent, "Your turn is over: the TV has moved on to the next singer. Thanks for singing!");
  assert.equal(mic.stopped, 1, "the microphone is off");
  assert.equal(wakeLock.held, 0);
  assert.equal(page.el("stop").hidden, true);
  assert.equal(page.el("level").hidden, true);
  assert.equal(page.el("camera-box").hidden, true);
  assert.equal(page.el("start-box").hidden, true, "the turn is over: scan the next code to sing again");
});

test("coming back to the page asks for the lock again, since the browser drops it in the background", async () => {
  wakeLock.sentinels = [];
  await startMic();
  await page.document.hide();
  wakeLock.sentinels.forEach((s) => s.lose());
  assert.equal(wakeLock.held, 0);
  await page.document.show();
  await settle();
  assert.equal(wakeLock.held, 1);
  await page.el("stop").fire("click");
  await settle();
  await page.document.hide();
  await page.document.show();
  await settle();
  assert.equal(wakeLock.held, 0, "a stopped session does not take the lock back");
});

test("a refused lock is explained on the page and the connection carries on", async () => {
  wakeLock.refuse = new Error("Low battery");
  await startMic();
  assert.equal(page.el("wake-note").hidden, false);
  assert.match(page.el("wake-note").textContent, /could not keep the screen on.*Low battery/i);
  assert.match(page.el("wake-note").textContent, /still going to the player/i);
  assert.equal(page.el("stop").hidden, false);
  await playerJoins();
  assert.match(page.el("status").textContent, /^Connected/);
  wakeLock.refuse = null;
  await page.document.hide();
  await page.document.show();
  await settle();
  assert.equal(wakeLock.held, 1, "the lock is taken once the browser allows it");
  assert.equal(page.el("wake-note").hidden, true, "and the message goes away");
});

test("a lock lost while the page is showing is reported, and taken again when the page returns", async () => {
  await startMic();
  wakeLock.sentinels.at(-1)?.lose(); // e.g. battery saver
  assert.match(page.el("wake-note").textContent, /screen may sleep/i);
  await page.document.hide();
  await page.document.show();
  await settle();
  assert.equal(wakeLock.held, 1);
  assert.equal(page.el("wake-note").hidden, true);
});

test("a lock the browser drops in the background is no cause for a message", async () => {
  await startMic();
  await page.document.hide();
  wakeLock.sentinels.at(-1)?.lose();
  assert.equal(page.el("wake-note").hidden, true);
});

test("without the Wake Lock API a hidden looping video keeps the screen on, and the page says so", async () => {
  delete nav.wakeLock;
  try {
    await startMic();
    const video = page.el("wake-video");
    assert.equal(video.played, 1);
    assert.equal(video.paused, false);
    assert.match(page.el("wake-note").textContent, /this browser cannot lock the screen.*playing a video/i);
    assert.equal(page.el("wake-note").hidden, false);
    await page.el("stop").fire("click");
    assert.equal(video.paused, true);
    assert.equal(page.el("wake-note").hidden, true);

    page.el("wake-video").playResult = () => Promise.reject(new Error("blocked"));
    await startMic();
    assert.match(page.el("wake-note").textContent, /could not keep the screen on.*blocked/i);
    assert.equal(page.el("stop").hidden, false);
  } finally {
    page.el("wake-video").playResult = () => Promise.resolve();
    nav.wakeLock = wakeLock;
    await page.el("stop").fire("click");
  }
});

/** The phone joined, with its camera on (a recording is a video: there is nothing to record without one). */
async function singingWithCamera(): Promise<FakeSocket> {
  const stream = fakeStream(["audio"]);
  getUserMedia = async (c) => ((c as { audio: unknown }).audio ? stream : ({ getVideoTracks: () => [fakeTrack("video")] } as unknown as MediaStream));
  await page.el("stop").fire("click");
  await page.el("start-mic").fire("click");
  await settle();
  await page.el("camera-toggle").fire("click");
  await settle();
  return FakeSocket.last;
}

test("recording is off by default and offered once the camera is on; the singer's tap asks, and the phone says clearly when it is on", async () => {
  await page.el("stop").fire("click");
  await page.el("start-mic").fire("click");
  await settle();
  assert.equal(page.el("record-box").hidden, true, "no camera, nothing to record");
  const socket = await singingWithCamera();
  assert.equal(page.el("record-box").hidden, false);
  assert.equal(page.el("record-toggle").textContent, "Record this performance");
  assert.equal(page.el("record-badge").hidden, true, "off until the singer says so");
  assert.equal(socket.sent.some((m) => (m as { type: string }).type === "record"), false, "nothing is asked of the TV by itself");

  page.el("record-overlay").checked = true;
  await page.el("record-toggle").fire("click");
  assert.deepEqual(socket.sent.at(-1), { type: "record", on: true, overlay: true });
  assert.equal(page.el("record-badge").hidden, true, "not on until the TV says so");
  socket.receive({ type: "record-state", state: "on" });
  assert.equal(page.el("record-badge").hidden, false);
  assert.match(page.el("record-badge").textContent, /Recording/);
  assert.equal(page.el("record-toggle").textContent, "Stop recording");

  await page.el("record-toggle").fire("click");
  assert.deepEqual(socket.sent.at(-1), { type: "record", on: false, overlay: false });
  socket.receive({ type: "record-state", state: "off" });
  assert.equal(page.el("record-badge").hidden, true);
  assert.equal(page.el("record-toggle").textContent, "Record this performance");
});

test("on a turn with no account the phone explains why nothing is recorded", async () => {
  const socket = await singingWithCamera();
  await page.el("record-toggle").fire("click");
  socket.receive({ type: "record-state", state: "needs-account" });
  assert.equal(page.el("record-badge").hidden, true);
  assert.equal(page.el("record-note").hidden, false);
  assert.match(page.el("record-note").textContent, /queue the song yourself, signed in/i);
  assert.equal(page.el("record-toggle").textContent, "Record this performance");
  socket.receive({ type: "record-state", state: "off" });
  assert.equal(page.el("record-note").hidden, true);
});

test("with no host on the TV the phone says a host must sign in there", async () => {
  const socket = await singingWithCamera();
  await page.el("record-toggle").fire("click");
  socket.receive({ type: "record-state", state: "needs-host" });
  assert.equal(page.el("record-badge").hidden, true);
  assert.equal(page.el("record-note").hidden, false);
  assert.match(page.el("record-note").textContent, /a host must be signed in on the TV/i);
});

test("turning the camera off ends the say-so, and a performance that ends puts the phone back to off", async () => {
  const socket = await singingWithCamera();
  await page.el("record-toggle").fire("click");
  socket.receive({ type: "record-state", state: "on" });
  await page.el("camera-toggle").fire("click");
  await settle();
  assert.deepEqual(socket.sent.at(-1), { type: "record", on: false, overlay: false });
  assert.equal(page.el("record-box").hidden, true);
  assert.equal(page.el("record-badge").hidden, true);
});

test("Stop still says Stopped. when the stopped link's socket reports that it closed", async () => {
  await page.el("stop").fire("click"); // the earlier tests left their sessions running
  await page.el("start-mic").fire("click");
  await settle();
  const socket = FakeSocket.last;
  socket.receive({ type: "peer", state: "joined" });
  await settle();
  FakePc.last.connect();
  await page.el("stop").fire("click");
  await settle(); // the socket reports the close Stop asked for, after the page moved on
  assert.equal(socket.closed, true);
  assert.equal(page.el("status").textContent, "Stopped.");
  assert.equal(page.el("start-box").hidden, false, "it offers to start again");
});

test("a dropped connection says the phone is reconnecting, not that it is disconnected", async () => {
  await page.el("stop").fire("click"); // the earlier tests left their sessions running
  await page.el("start-mic").fire("click");
  await settle();
  const socket = FakeSocket.last;
  socket.receive({ type: "resume", secret: "s" });
  await playerJoins();
  socket.closed = true;
  socket.onclose?.({ code: 1006 }); // the network dropped it
  assert.equal(page.el("status").textContent, "Connection lost. Reconnecting...");
  assert.equal(page.el("status").dataset["state"], "reconnecting");
  assert.equal(page.el("stop").hidden, false, "the singer can still stop");
  await page.el("stop").fire("click"); // and the waiting attempt goes with it
  assert.equal(page.el("status").textContent, "Stopped.");
});

test("a phone that is singing offers to join the turn as a duet voice or to compete, one at a time, and can leave it", async () => {
  await page.el("stop").fire("click");
  assert.equal(page.el("join-box").hidden, true, "nothing to join before the microphone is on");
  await page.el("start-mic").fire("click");
  await settle();
  const socket = FakeSocket.last;
  assert.equal(page.el("join-box").hidden, false);
  await page.el("join-duet").fire("click");
  assert.deepEqual(socket.sent.at(-1), { type: "seat", join: "duet" });
  assert.equal(page.el("join-duet").attributes["aria-pressed"], "true");
  await page.el("join-compete").fire("click");
  assert.deepEqual(socket.sent.at(-1), { type: "seat", join: "compete" });
  assert.equal(page.el("join-duet").attributes["aria-pressed"], "false");
  assert.equal(page.el("join-compete").attributes["aria-pressed"], "true");
  await page.el("join-compete").fire("click");
  assert.deepEqual(socket.sent.at(-1), { type: "seat", join: "" }, "a second tap leaves it");
  assert.equal(page.el("join-compete").attributes["aria-pressed"], "false");
  await page.el("stop").fire("click");
  assert.equal(page.el("join-box").hidden, true);
});
