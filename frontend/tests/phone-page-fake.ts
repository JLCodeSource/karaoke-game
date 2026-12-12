// phone.html as the page tests stand it up: its elements, and the browser it asks for the microphone, the screen lock,
// the room's socket and the call. A test sets `location` and `localStorage` first, then imports the page.
import { FakeWakeLock, installPage, setGlobal } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";

export const phonePageIds = ["status", "start-box", "start-mic", "camera-box", "camera-toggle", "camera-flip", "camera-note", "record-box", "record-toggle", "record-overlay", "record-badge", "record-note", "stop", "preview", "level", "wake-note", "wake-video", "disconnect", "home-link", "join-box", "join-duet", "join-compete"];

export function installPhonePage(): ReturnType<typeof installPage> {
  const page = installPage(phonePageIds, { preview: "video", "wake-video": "video", "record-overlay": "input", disconnect: "button" });
  page.el("level").append(page.document.createElement("div"));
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
  return page;
}
