import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeWakeLock, installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";

const ids = ["status", "start-box", "start-mic", "start-cam", "stop", "preview", "level", "wake-note", "wake-video"];
const page = installPage(ids, { preview: "video", "wake-video": "video" });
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

  FakeSocket.last.receive({ type: "peer", state: "joined" });
  await settle();
  FakePc.last.connect();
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

test("Start camera also previews the phone's own video", async () => {
  const stream = fakeStream(["audio", "video"]);
  const asked: { video: unknown }[] = [];
  getUserMedia = async (c) => (asked.push(c as { video: unknown }), stream);
  await page.el("start-cam").fire("click");
  await settle();
  assert.deepEqual(asked[0]?.video, { facingMode: "user", width: { ideal: 640 } });
  assert.equal(page.el("preview").srcObject, stream);
  assert.equal(page.el("preview").hidden, false);
  assert.equal(page.el("preview").played, 1);
});

test("a refused microphone shows the reason and brings the start buttons back", async () => {
  getUserMedia = async () => { throw new Error("Permission denied"); };
  await page.el("start-mic").fire("click");
  assert.equal(page.el("status").textContent, "Could not use the microphone: Permission denied");
  assert.equal(page.el("start-box").hidden, false);
  getUserMedia = () => Promise.reject("nope");
  await page.el("start-cam").fire("click");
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
  FakeSocket.last.receive({ type: "peer", state: "joined" });
  await settle();
  FakePc.last.connect();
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
