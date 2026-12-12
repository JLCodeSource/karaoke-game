// The music page offers a visible, keyboard-reachable way into the listening lab (pf-gra).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (name: string) => readFileSync(new URL(`../${name}`, import.meta.url), "utf8");
const music = read("music.html");
const anchors = [...music.slice(music.indexOf("<main>")).matchAll(/<a\b([^>]*)>([^<]*)<\/a>/g)];
const [labLink, ...others] = anchors.filter(([, attrs]) => /href="lab\.html"/.test(attrs ?? ""));

test("the music page links to the listening lab page, once", () => {
  assert.ok(labLink, "the lab link exists");
  assert.equal(others.length, 0);
  assert.match(labLink[2] ?? "", /listening lab/i);
  assert.match(read("lab.html"), /<title>Listening lab · Karaoke Knight<\/title>/); // the href points at a page that exists
});

test("the lab link is a real anchor, so the keyboard reaches it, and it is not hidden", () => {
  assert.ok(labLink, "the lab link exists");
  assert.doesNotMatch(labLink[1] ?? "", /tabindex="-1"|hidden/);
});
