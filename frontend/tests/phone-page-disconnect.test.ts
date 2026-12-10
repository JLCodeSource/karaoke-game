// The phone page's Disconnect button: the microphone stops, the room is left, and the device goes back to the app.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { FakeWakeLock, installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { memoryStorage, missingIds } from "./helpers.ts";

const ids = ["status", "start-box", "start-mic", "camera-box", "camera-toggle", "camera-flip", "camera-note", "record-box", "record-toggle", "record-overlay", "record-badge", "record-note", "stop", "preview", "level", "wake-note", "wake-video", "disconnect", "home-link"];
const page = installPage(ids, { preview: "video", "wake-video": "video", "record-overlay": "input", disconnect: "button" });
page.el("level").append(page.document.createElement("div"));
const navigated: string[] = [];
setGlobal("location", { hash: "#room=r1&token=t1", origin: "https://game.test", assign: (url: string) => void navigated.push(url) });
setGlobal("navigator", { mediaDevices: { getUserMedia: async () => fakeStream(["audio"]) }, wakeLock: new FakeWakeLock() });
setGlobal("AudioContext", class {
  createAnalyser() {
    return { fftSize: 4, getFloatTimeDomainData: (a: Float32Array) => a.fill(0.1) };
  }
  createMediaStreamSource() {
    return { connect() {} };
  }
  close() {}
});
setGlobal("requestAnimationFrame", () => 0);
setGlobal("localStorage", memoryStorage());
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
await import("../js/phone-page.js");

test("the page declares a Disconnect button, in plain words", () => {
  const html = readFileSync(new URL("../phone.html", import.meta.url), "utf8");
  assert.deepEqual(missingIds(html, ids), []);
  assert.match(html, /<button id="disconnect"[^>]*>Disconnect<\/button>/);
  assert.equal(page.el("disconnect").hidden, false, "there from the start, not only once the microphone is on");
});

test("Disconnect before the microphone was started just goes back to the app", async () => {
  await page.el("disconnect").fire("click");
  assert.deepEqual(navigated, ["/"]);
});

test("Disconnect with the microphone on leaves the room and offers to Reconnect to the same seat, with a way back to the app", async () => {
  navigated.length = 0;
  await page.el("start-mic").fire("click");
  await settle();
  const socket = FakeSocket.last;
  socket.receive({ type: "resume", secret: "s3cret" });
  await settle();
  await page.el("disconnect").fire("click");
  await settle();
  assert.equal(socket.closed, true);
  assert.equal(page.el("status").textContent, "Disconnected.");
  assert.deepEqual(navigated, [], "the page stays, to come back from");
  assert.equal(page.el("start-box").hidden, false);
  assert.equal(page.el("start-mic").textContent, "Reconnect");
  assert.equal(page.el("home-link").hidden, false);
  assert.equal(page.el("disconnect").hidden, true);

  await page.el("start-mic").fire("click");
  await settle();
  assert.match(FakeSocket.last.url, /rooms\/r1\/ws/);
  assert.match(FakeSocket.last.url, /&resume=s3cret$/);
  assert.equal(page.el("home-link").hidden, true);
  assert.equal(page.el("disconnect").hidden, false);
});
