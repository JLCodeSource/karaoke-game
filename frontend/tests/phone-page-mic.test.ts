// The phone page's microphone list: a clip mic is used by default, the singer's own choice is remembered, and plugging
// or unplugging mid-song switches and says so.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeWakeLock, installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream, fakeTrack } from "./fake-rtc.ts";

const ids = ["status", "start-box", "start-mic", "camera-box", "camera-toggle", "camera-flip", "camera-note", "record-box", "record-toggle", "record-overlay", "record-badge", "record-note", "stop", "preview", "level", "wake-note", "wake-video", "disconnect", "home-link", "join-box", "join-duet", "join-compete", "mic-box", "mic-select", "mic-note"];
const page = installPage(ids, { preview: "video", "wake-video": "video", "record-overlay": "input", disconnect: "button", "mic-select": "select" });
for (const id of ["mic-box", "mic-note"]) page.el(id).hidden = true;
page.el("level").append(page.document.createElement("div"));

const stored = new Map<string, string>();
setGlobal("localStorage", { getItem: (k: string) => stored.get(k) ?? null, setItem: (k: string, v: string) => void stored.set(k, v), removeItem: (k: string) => void stored.delete(k) });

const device = (deviceId: string, label: string) => ({ deviceId, label, kind: "audioinput" });
const phoneMic = device("phone", "Speakerphone");
const clip = device("clip", "USB-Audio - Clip Mic");
const headset = device("wired", "Wired headset");
let plugged = [phoneMic, clip];
let broken = new Set<string>();
let changed = new Set<() => void>();

/** A track from this device, as the browser reports it. */
const trackFrom = (deviceId: string) => Object.assign(fakeTrack("audio"), { getSettings: () => ({ deviceId }) });
const wanted = (c: MediaStreamConstraints) => ((c.audio as MediaTrackConstraints).deviceId as { exact: string } | undefined)?.exact;
const asked: string[] = [];
const mediaDevices = {
  async getUserMedia(c: MediaStreamConstraints) {
    const id = wanted(c);
    if (id === undefined) {
      const stream = fakeStream([]);
      stream.addTrack(trackFrom("phone")); // the browser's own choice
      return stream;
    }
    asked.push(id);
    if (broken.has(id)) throw new Error("Device in use");
    return { getAudioTracks: () => [trackFrom(id)] };
  },
  enumerateDevices: async () => plugged,
  addEventListener: (_type: string, fn: () => void) => void changed.add(fn),
  removeEventListener: (_type: string, fn: () => void) => void changed.delete(fn),
};
setGlobal("location", { hash: "#room=r1&token=t1", origin: "https://game.test" });
setGlobal("navigator", { mediaDevices, wakeLock: new FakeWakeLock() });
const meters: MediaStreamTrack[] = [];
setGlobal("AudioContext", class {
  createAnalyser() {
    return { fftSize: 4, getFloatTimeDomainData: (a: Float32Array) => a.fill(0) };
  }
  createMediaStreamSource(stream: MediaStream) {
    meters.push(...stream.getAudioTracks());
    return { connect() {} };
  }
  close() {}
});
setGlobal("requestAnimationFrame", () => {});
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);

await import("../js/phone-page.js");

const options = () => page.el("mic-select").children.map((o) => [o.value, o.textContent]);
const sent = () => (FakePc.last.senders[0]?.track as MediaStreamTrack).getSettings().deviceId;
const metered = () => meters.at(-1)?.getSettings().deviceId;

async function plug(devices: typeof plugged): Promise<void> {
  plugged = devices;
  changed.forEach((fn) => fn());
  await settle();
}
async function start(): Promise<void> {
  await page.el("start-mic").fire("click");
  await settle();
  FakeSocket.last.receive({ type: "peer", state: "joined" });
  await settle();
}
async function choose(id: string): Promise<void> {
  page.el("mic-select").value = id;
  await page.el("mic-select").fire("change");
  await settle();
}

test("a clip mic is used from the start, and the level meter listens to it", async () => {
  await start();
  assert.equal(page.el("mic-box").hidden, false);
  assert.deepEqual(options(), [["phone", "Speakerphone"], ["clip", "USB-Audio - Clip Mic"]]);
  assert.equal(page.el("mic-select").value, "clip");
  assert.equal(sent(), "clip");
  assert.equal(metered(), "clip");
  assert.equal(page.el("mic-note").hidden, true);
});

test("the singer's own choice is used and remembered on this phone", async () => {
  await choose("phone");
  assert.equal(sent(), "phone");
  assert.equal(metered(), "phone");
  assert.equal(stored.get("phone-mic"), "phone");
  await page.el("stop").fire("click");
  assert.equal(page.el("mic-box").hidden, true);
  assert.equal(changed.size, 0);
  asked.length = 0;
  await start();
  assert.equal(page.el("mic-select").value, "phone");
  assert.deepEqual(asked, [], "already on it: nothing to switch");
});

test("unplugging and plugging in mid-song switches the mic and says so", async () => {
  await choose("clip");
  await plug([phoneMic]);
  assert.equal(sent(), "phone");
  assert.equal(page.el("mic-select").value, "phone");
  assert.equal(page.el("mic-note").textContent, "Microphone changed: now using Speakerphone.");
  await plug([phoneMic, headset, clip]);
  assert.equal(sent(), "clip", "the one chosen before is back");
  assert.equal(page.el("mic-note").textContent, "Microphone changed: now using USB-Audio - Clip Mic.");
});

test("a microphone that will not start is explained, and the one in use stays", async () => {
  broken = new Set(["wired"]);
  await choose("wired");
  assert.equal(page.el("mic-note").textContent, "Could not use that microphone: Device in use");
  assert.equal(page.el("mic-select").value, "clip");
  assert.equal(sent(), "clip");
});
