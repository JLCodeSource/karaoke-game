// The viewer page (watch.html): someone holding a share link watches that one recording and nothing else
// (karaoke-video-share-link).
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { missingIds } from "./helpers.ts";
import { TOKEN, WATCH_IDS, mediaIn, openViewer } from "./watch-page-fake.ts";

const HTML = new URL("../watch.html", import.meta.url);

test("watch.html is a bare player: its elements, one stylesheet and module, no links, no inline style, no referrer", () => {
  assert.ok(existsSync(HTML), "watch.html is missing");
  const html = readFileSync(HTML, "utf8");
  assert.deepEqual(missingIds(html, WATCH_IDS), []);
  assert.match(html, /<link rel="stylesheet" href="css\/watch.css">/);
  assert.ok(existsSync(new URL("../css/watch.css", import.meta.url)), "css/watch.css is missing");
  assert.deepEqual(html.match(/<script[^>]*>/g), ['<script type="module" src="js/watch-page.js">']);
  assert.doesNotMatch(html, /<a\s/, "nothing to wander off to: the link opens one recording");
  assert.match(html, /<meta name="referrer" content="no-referrer">/);
  assert.doesNotMatch(html, /<style|\sstyle=/);
});

const { page, sent } = await openViewer(`#${TOKEN}`);

test("the link's token is looked up once and the one recording plays from its own address", () => {
  assert.deepEqual(sent, [`GET /api/v1/shared/${TOKEN}`]);
  const media = mediaIn(page.el("player"));
  assert.equal(media?.tagName, "VIDEO");
  assert.equal(media?.src, `/api/v1/shared/${TOKEN}/media`);
  assert.equal(media?.attributes["controls"], "");
  assert.equal(page.el("player").children.length, 1, "one player and nothing else");
  assert.match(page.el("when").textContent, /Recorded/);
  assert.equal(page.el("message").textContent, "");
});
