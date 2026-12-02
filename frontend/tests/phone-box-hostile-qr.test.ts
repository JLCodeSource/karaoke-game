// The "Use phone" box when the room's QR code comes back with something that could run in it: no code is shown, and
// the link is, so the phone can still be joined.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal } from "./fake-dom.ts";
import { FakePc, FakeSocket, streamOf } from "./fake-rtc.ts";
import { fetchStub, reply } from "./helpers.ts";
import { setupPhoneBox } from "../js/phone-box.js";

const page = installPage(["phone", "phone-status", "phone-video", "phone-qr", "phone-link", "phone-box", "status"], { phone: "button", "phone-video": "video" });
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("location", { origin: "https://game.test:8443" });
const hostile = '<svg onload="alert(1)"><script>alert(2)</script></svg>';
setGlobal("fetch", fetchStub(() => reply({ room: "r1", player_token: "tk", join_url: "https://game.test:8443/phone.html#room=r1&token=pt", qr_svg: hostile })));
setupPhoneBox(() => undefined, { makeStream: streamOf });

test("a QR the server drew with a script in it is not shown, and the link still is", async () => {
  page.el("phone-box").hidden = true;
  await page.el("phone").fire("click");
  assert.deepEqual(page.el("phone-qr").nodes, []);
  assert.equal(page.el("phone-qr").innerHTML, "", "nothing went in as markup either");
  assert.equal(page.el("phone-link").textContent, "https://game.test:8443/phone.html");
  assert.equal(page.el("phone-box").hidden, false);
});
