// The player shows the cover art a song came with (an import from the music folder), and nothing for a song without.
import { test } from "node:test";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply, readCss } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const { page } = installPlayer("?debug=1"); // the song-id box, for opening songs by hand
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/with") return reply(songPayload({ cover_url: "/api/v1/songs/with/cover" }));
    if (url === "/songs/without") return reply(songPayload());
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

const open = async (id: string) => {
  page.el("song-id").value = id;
  await page.el("song-form").fire("submit");
  await settle();
};

test("a song with cover art shows it beside the title", async () => {
  await open("with");
  assert.equal(page.el("cover").src, "/api/v1/songs/with/cover");
  assert.equal(page.el("cover").hidden, false);
  assert.equal(page.el("cover").alt, "", "decoration: the title already names the song");
});

test("a song without cover art shows none, even after one that had it", async () => {
  await open("without");
  assert.equal(page.el("cover").hidden, true);
  assert.equal(page.el("cover").src, "");
});

// TV mode (?tv=1): player.html hides the heading and every control, so the cover must not live in them ----------------

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
const css = readCss("player"); // the page's rules
const tvRules = [...css.matchAll(/(body\.tv[^{]*)\{([^}]*)\}/g)].map(([, selector = "", body = ""]) => ({ selector, body }));

test("the cover is not inside the heading that TV mode hides", () => {
  const heading = html.match(/<h1\b[\s\S]*?<\/h1>/)?.[0] ?? "";
  assert.ok(html.includes('id="cover"'));
  assert.doesNotMatch(heading, /id="cover"/);
});

test("TV mode does not hide the cover, and shows it big enough to see across the room", () => {
  const hiding = tvRules.filter(({ body }) => /display:\s*none/.test(body));
  assert.ok(hiding.length > 0, "the walk found the rules that hide things");
  assert.ok(hiding.every(({ selector }) => !/#cover\b/.test(selector)), "no rule hides #cover");
  const sizing = tvRules.find(({ selector }) => /#cover\b/.test(selector));
  assert.match(sizing?.body ?? "", /width:\s*\d+vh/);
});
