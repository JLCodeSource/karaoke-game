// The player in TV mode with a real microphone to come (no ?fakemic): the page is marked for the TV stylesheet, and the
// phone link opens by itself, because nobody touches the TV to press "Use phone".
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { FakePc, FakeSocket } from "./fake-rtc.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1&tv=1&singer=Ann");
const { page } = player;
setGlobal("window", { ...(globalThis as unknown as { window: object }).window, parent: { postMessage() {} } });
setGlobal("navigator", {});
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
const requests: string[] = [];
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    requests.push(`${init?.method ?? "GET"} ${url}`);
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/phone/rooms") return reply({ room: "r1", player_token: "tk", join_url: "https://game.test/phone.html#room=r1&token=pt", qr_svg: "<svg/>" });
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

test("the page is marked as a TV page, for the stylesheet that hides the controls", () => {
  assert.equal(page.document.body.classList.contains("tv"), true);
});

test("the phone's QR code is up without anyone pressing anything", () => {
  assert.ok(requests.includes("POST /api/v1/phone/rooms"));
  assert.equal(page.el("phone-box").hidden, false);
  assert.equal(page.el("phone-qr").children[0]?.tagName, "svg");
});
