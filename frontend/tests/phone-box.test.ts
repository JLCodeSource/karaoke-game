import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream, streamOf } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { setupPhoneBox } from "../js/phone-box.js";

const page = installPage(["phone", "phone-status", "phone-video", "phone-qr", "phone-link", "phone-box", "status"], { phone: "button", "phone-video": "video" });
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("location", { origin: "https://game.test:8443" });
let roomReply = () => reply({ room: "r1", player_token: "tk", join_url: "https://game.test:8443/phone.html#room=r1&token=pt", qr_svg: "<svg/>" });
setGlobal("fetch", fetchStub(() => roomReply()));

const streams: { stream: MediaStream; link: unknown }[] = [];
setupPhoneBox((stream, link) => streams.push({ stream, link }), { makeStream: streamOf });

test("a failed link shows the error, lets the button be pressed again", async () => {
  roomReply = () => reply({}, { status: 500 });
  await page.el("phone").fire("click");
  assert.equal(page.el("status").textContent, "Could not open a phone link (500)");
  assert.equal(page.el("phone").disabled, false);
  roomReply = () => { throw "odd"; };
  await page.el("phone").fire("click");
  assert.equal(page.el("status").textContent, "odd");
});

test("the QR box shows the link without its secret, then the phone's stream reaches the player with its video", async () => {
  roomReply = () => reply({ room: "r1", player_token: "tk", join_url: "https://game.test:8443/phone.html#room=r1&token=pt", qr_svg: "<svg/>" });
  page.el("phone-box").hidden = true;
  await page.el("phone").fire("click");
  assert.equal(page.el("phone").disabled, true);
  assert.equal(page.el("phone-qr").children[0]?.tagName, "svg");
  assert.equal(page.el("phone-link").textContent, "https://game.test:8443/phone.html");
  assert.equal(page.el("phone-box").hidden, false);
  assert.equal(page.el("phone-status").textContent, "Scan with your phone's camera, then tap Start microphone.");
  assert.match(FakeSocket.last.url, /^wss:\/\/game\.test:8443\/api\/v1\/phone\/rooms\/r1\/ws\?role=player&token=tk$/);

  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "x" } });
  await settle();
  const video = fakeStream(["audio", "video"]);
  FakePc.last.ontrack?.({ streams: [video] });
  assert.equal(page.el("phone-video").hidden, false);
  assert.equal(page.el("phone-video").srcObject, video);
  assert.equal(page.el("phone-video").played, 1);
  assert.equal(streams.length, 1);
  assert.ok(streams[0]?.link, "the link is handed over with the stream");

  FakePc.last.connect();
  assert.equal(page.el("phone-status").textContent, "Phone connected.");
  // an audio-only phone, whose video cannot play, hides the video
  page.el("phone-video").playResult = () => Promise.reject(new Error("no"));
  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "y" } });
  await settle();
  FakePc.last.ontrack?.({ streams: [fakeStream(["audio"])] });
  await settle();
  assert.equal(page.el("phone-video").hidden, true);
  assert.equal(streams.length, 2);
  FakeSocket.last.receive({ type: "peer", state: "left" });
  assert.equal(page.el("phone-status").textContent, "Phone disconnected. Scan again to reconnect.");
});

test("pressing the button again while a link is open does nothing", async () => {
  const before = FakeSocket.all.length;
  await page.el("phone").fire("click");
  assert.equal(FakeSocket.all.length, before);
});

test("a QR the server drew with a script in it is not shown, and the link still is", async () => {
  roomReply = () => reply({ room: "r1", player_token: "tk", join_url: "https://game.test:8443/phone.html#room=r1&token=pt", qr_svg: '<svg onload="alert(1)"><script>alert(2)</script></svg>' });
  page.el("phone-qr").replaceChildren();
  page.el("phone-box").hidden = true;
  await page.el("phone").fire("click");
  assert.deepEqual(page.el("phone-qr").nodes, []);
  assert.equal(page.el("phone-qr").innerHTML, "", "nothing went in as markup either");
  assert.equal(page.el("phone-link").textContent, "https://game.test:8443/phone.html");
  assert.equal(page.el("phone-box").hidden, false);
});
