// The player opened over plain http: no audioWorklet, so it says up front that phone microphones need https, offers
// the secure address.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { FakeMediaStream, FakePc, FakeSocket } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1");
const { page } = player;
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("MediaStream", FakeMediaStream);
setGlobal("window", { ...(globalThis as unknown as { window: object }).window, isSecureContext: false });
setGlobal("location", { search: "?id=s1", href: "http://192.0.2.20:8000/player.html?id=s1", origin: "http://192.0.2.20:8000" });
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/s1") return reply(songPayload());
    if (url.endsWith("/api/v1/phone/remote")) return reply({ url: "https://192.0.2.20:8443/remote.html", https: true, qr_svg: "<svg></svg>" });
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

test("the player says phone microphones need https and links the same page on the https address", () => {
  assert.equal(page.el("secure-note").hidden, false);
  assert.match(page.el("secure-note").textContent, /need this page opened over HTTPS/);
  assert.equal(page.el("secure-switch").href, "https://192.0.2.20:8443/player.html?id=s1");
});
