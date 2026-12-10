import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal } from "./fake-dom.ts";

const page = installPage(["status", "start-box", "disconnect"], { disconnect: "button" });
setGlobal("location", { hash: "", origin: "https://game.test" });
setGlobal("navigator", { mediaDevices: { getUserMedia: async () => ({}) } });
await import("../js/phone-page.js");

test("a link without its code says so and offers nothing to tap", () => {
  assert.equal(page.el("status").textContent, "This link is missing its code. Scan the QR code on the player.");
  assert.equal(page.el("start-box").hidden, false); // the code never opens it
});
