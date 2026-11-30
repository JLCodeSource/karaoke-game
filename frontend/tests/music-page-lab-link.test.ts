// The music page offers a visible, keyboard-reachable way into the listening lab (pf-gra).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../music.html", import.meta.url), "utf8");
const main = html.slice(html.indexOf("<main>"));
const labLink = /<a\b([^>]*)>([^<]*)<\/a>/g;
const links = [...main.matchAll(labLink)].filter((m) => /href="lab\.html"/.test(m[1] ?? ""));

test("the music page links to the listening lab page", () => {
  assert.equal(links.length, 1);
  assert.match(links[0]?.[2] ?? "", /listening lab/i);
});

test("the lab link is a real anchor, so the keyboard reaches it, and it is not hidden", () => {
  assert.ok(links[0], "the lab link exists");
  const attrs = links[0][1] ?? "";
  assert.doesNotMatch(attrs, /tabindex="-1"|hidden|aria-hidden/);
  const lab = new URL("../lab.html", import.meta.url);
  assert.ok(readFileSync(lab, "utf8").includes("Listening lab")); // href points at a page that exists
});
