// The phone page's Disconnect button: the microphone stops, the room is left, and the page offers to Reconnect.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { setGlobal, settle } from "./fake-dom.ts";
import { installPhonePage, phonePageIds as ids } from "./phone-page-fake.ts";
import { FakeSocket } from "./fake-rtc.ts";
import { memoryStorage, missingIds } from "./helpers.ts";

const page = installPhonePage();
const navigated: string[] = [];
setGlobal("location", { hash: "#room=r1&token=t1", origin: "https://game.test", assign: (url: string) => void navigated.push(url) });
setGlobal("localStorage", memoryStorage());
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
  page.el("home-link").textContent = "Back to the app"; // the link inside it, as phone.html has it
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
  assert.equal(page.el("home-link").textContent, "Back to the app", "hiding the link must not empty it");
  assert.equal(page.el("disconnect").hidden, false);
});
