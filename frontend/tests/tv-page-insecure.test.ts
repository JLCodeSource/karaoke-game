// The TV page opened over plain http: it says phone microphones need https and offers the secure address, with a
// click (no automatic redirect). The e2e runs on localhost, a secure context, so this is the guard for the other case.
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
    if (url.endsWith("/api/v1/phone/remote")) return reply({ url: "https://192.0.2.20:8443/remote.html", https: true, qr_svg: '<svg viewBox="0 0 33 33"></svg>' });
    return reply({}, { status: 404 });
  }),
);
setGlobal("EventSource", class { addEventListener(): void {} close(): void {} });
setGlobal("window", { isSecureContext: false, addEventListener: () => {} });
setGlobal("location", { search: "", origin: "http://192.0.2.20:8000", href: "http://192.0.2.20:8000/tv.html" });
await import("../js/tv-page.js");
await settle();

test("before any phone joins the TV says phone microphones need https and links the secure address", () => {
  assert.equal(page.el("tv-secure-note").hidden, false);
  assert.match(page.el("tv-secure-note").textContent, /need this page opened over HTTPS/);
  assert.equal(page.el("tv-secure-switch").hidden, false);
  assert.equal(page.el("tv-secure-switch").href, "https://192.0.2.20:8443/tv.html");
});
