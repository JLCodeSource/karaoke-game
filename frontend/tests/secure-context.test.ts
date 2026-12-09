import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage } from "./fake-dom.ts";
import { insecureNotice, showSecureNotice } from "../js/secure-context.js";

const remote = { url: "https://192.0.2.20:8443/remote.html", https: true };

test("a secure page, or a browser that does not say, gets no notice", () => {
  assert.equal(insecureNotice(true, "https://192.0.2.20:8443/tv.html", remote), null);
  assert.equal(insecureNotice(undefined, "http://192.0.2.20:8000/tv.html", remote), null);
});

test("an insecure page is told phone microphones need https, and is offered this page on the https address", () => {
  const notice = insecureNotice(false, "http://192.0.2.20:8000/tv.html?results=5#a", remote);
  assert.match(notice?.text ?? "", /Phone microphones need this page opened over HTTPS/);
  assert.equal(notice?.switchUrl, "https://192.0.2.20:8443/tv.html?results=5#a");
});

test("with no https address on the server there is nothing to switch to, and the notice says so", () => {
  const notice = insecureNotice(false, "http://192.0.2.20:8000/tv.html", { url: "http://192.0.2.20:8000/remote.html", https: false });
  assert.equal(notice?.switchUrl, null);
  assert.match(notice?.text ?? "", /HTTPS is not set up/);
});

test("the notice and its switch link are drawn, and taken away again", () => {
  const page = installPage(["note", "switch"], { switch: "a" });
  page.el("note").hidden = true;
  page.el("switch").hidden = true;
  showSecureNotice("note", "switch", { text: "Use https", switchUrl: "https://192.0.2.20:8443/tv.html" });
  assert.equal(page.el("note").hidden, false);
  assert.equal(page.el("note").textContent, "Use https");
  assert.equal(page.el("switch").hidden, false);
  assert.equal(page.el("switch").textContent, "Switch to the secure address");
  assert.equal(page.el("switch").href, "https://192.0.2.20:8443/tv.html");
  showSecureNotice("note", "switch", { text: "No https here", switchUrl: null });
  assert.equal(page.el("switch").hidden, true);
  showSecureNotice("note", "switch", null);
  assert.equal(page.el("note").hidden, true);
});
