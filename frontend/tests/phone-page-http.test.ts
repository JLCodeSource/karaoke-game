import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal } from "./fake-dom.ts";

const page = installPage(["status", "start-box", "disconnect"], { disconnect: "button" });
setGlobal("location", { hash: "#room=r&token=t", origin: "http://192.0.2.5:5000" });
setGlobal("navigator", {});
await import("../js/phone-page.js");

test("without a microphone API (plain HTTP) it points to the HTTPS doc", () => {
  assert.equal(page.el("status").textContent, "This page needs HTTPS to use the microphone (see docs/https.md).");
  assert.equal(page.el("start-box").hidden, false);
});
