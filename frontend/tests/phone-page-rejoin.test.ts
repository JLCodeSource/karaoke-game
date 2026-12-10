// The phone page opened with no code in its address (a closed tab, the browser's history): it offers its kept seat.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeWakeLock, installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { memoryStorage } from "./helpers.ts";

const ids = ["status", "start-box", "start-mic", "camera-box", "camera-toggle", "camera-flip", "camera-note", "record-box", "record-toggle", "record-overlay", "record-badge", "record-note", "stop", "preview", "level", "wake-note", "wake-video", "disconnect", "home-link"];
const page = installPage(ids, { preview: "video", "wake-video": "video", "record-overlay": "input", disconnect: "button" });
page.el("level").append(page.document.createElement("div"));
const storage = memoryStorage({ "phone-rejoin": JSON.stringify({ room: "r1", token: "t1", secret: "s1", seen: Date.now() }) });
setGlobal("localStorage", storage);
setGlobal("location", { hash: "", origin: "https://game.test", assign: () => {} });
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
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
await import("../js/phone-page.js");

test("with a kept seat and no code, the page offers to Reconnect and does so with the seat's secret", async () => {
  assert.equal(page.el("start-box").hidden, false);
  assert.equal(page.el("start-mic").textContent, "Reconnect");
  await page.el("start-mic").fire("click");
  await settle();
  assert.match(FakeSocket.last.url, /rooms\/r1\/ws\?role=phone&token=t1&resume=s1$/);
});

test("a room that has ended sends the singer back to the QR code, and the seat is forgotten", async () => {
  FakeSocket.last.onclose?.({ code: 4404 });
  await settle();
  assert.match(page.el("status").textContent, /Scan the QR code/);
  assert.equal(page.el("start-box").hidden, true);
  assert.equal(storage.data.has("phone-rejoin"), false);
});
