// The TV page when the remote's QR code comes back with something that could run in it: no code is shown, and the
// address is, so a phone can still be pointed at the remote.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installTvPage } from "./tv-page-fake.ts";

const page = installTvPage();
manualTimers();
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [] });
    if (url.endsWith("/api/v1/phone/remote")) return reply({ url: "http://192.0.2.20:8080/remote.html", https: true, qr_svg: '<svg><foreignObject><img src=x onerror="alert(1)"/></foreignObject></svg>' });
    return reply({}, { status: 404 });
  }),
);
setGlobal("EventSource", class { addEventListener(): void {} close(): void {} });
setGlobal("window", { addEventListener: () => undefined });
setGlobal("location", { search: "", origin: "http://tv.test" });
setGlobal("navigator", { getAutoplayPolicy: () => "allowed" });
await import("../js/tv-page.js");
await settle();

test("a hostile remote QR shows no code, and still shows the address", () => {
  assert.deepEqual(page.el("tv-qr").nodes, []);
  assert.equal(page.el("tv-qr").innerHTML, "", "nothing went in as markup either");
  assert.equal(page.el("tv-remote-link").textContent, "http://192.0.2.20:8080/remote.html");
});
