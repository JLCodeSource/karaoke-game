// The one shared header (docs/design/one-app.md): the same places on every page, the current one marked.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal } from "./fake-dom.ts";
import { openHeader } from "./site-header-fake.ts";

setGlobal("location", { pathname: "/player.html" });
const page = await openHeader(401, {}, { nav: true });

test("every page's header leads to the library, the playing page and the account", () => {
  const links = page.el("site-nav").children;
  assert.deepEqual(links.map((a) => [a.textContent, a.href]), [["Library", "./"], ["Play", "tv.html"], ["Account", "account.html"]]);
});

test("the place you are in is marked", () => {
  const current = page.el("site-nav").children.filter((a) => a.attributes["aria-current"] === "page");
  assert.deepEqual(current.map((a) => a.textContent), ["Play"]);
});
