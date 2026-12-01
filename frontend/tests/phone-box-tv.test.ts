// In TV mode (the player framed by tv.html) the phone box sends the singer's video to the TV page by itself.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakeMediaStream, FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { setupPhoneBox } from "../js/phone-box.js";

const page = installPage(["phone", "phone-status", "phone-video", "phone-qr", "phone-link", "phone-box", "status"], { phone: "button", "phone-video": "video" });
const shown: (MediaStream | null)[] = [];
const tv = { karaokeTvVideo: { show: (stream: MediaStream | null) => void shown.push(stream) } };
setGlobal("window", { parent: tv });
setGlobal("location", { origin: "https://game.test", search: "?id=s1&tv=1&fakemic=0" });
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("MediaStream", FakeMediaStream);
setGlobal("fetch", fetchStub(() => reply({ room: "r1", player_token: "tk", join_url: "https://game.test/phone.html#room=r1&token=pt", qr_svg: "<svg/>" })));

test("a TV player sends the phone's video to the TV page, not to its own small preview", async () => {
  setupPhoneBox(() => {});
  await page.el("phone").fire("click");
  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "x" } });
  await settle();
  const phone = fakeStream(["audio", "video"]);
  FakePc.last.ontrack?.({ streams: [phone] });
  assert.deepEqual(shown, [phone]);
  assert.equal(page.el("phone-video").hidden, true);
  FakeSocket.last.receive({ type: "peer", state: "left" });
  assert.deepEqual(shown, [phone, null]);
});
