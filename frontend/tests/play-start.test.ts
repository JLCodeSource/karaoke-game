// player.html is two pages in one: it starts the party screen or the player, by its address.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installDeclaredPage } from "./fake-dom.ts";
import { startPlaying } from "../js/play-start.js";

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");

async function start(search: string) {
  const page = installDeclaredPage(html);
  const loaded: string[] = [];
  await startPlaying(search, page.document, async (module) => void loaded.push(module));
  return { page, loaded };
}

test("in party mode the party screen is shown, the page is marked for its styles, and the TV page's script runs", async () => {
  const { page, loaded } = await start("?mode=party&results=2");
  assert.equal(page.el("party").hidden, false);
  assert.equal(page.document.body.classList.contains("party"), true);
  assert.deepEqual(loaded, ["./tv-page.js"]);
});

test("the player, and the song inside the party screen's frame, start the player and leave the party screen hidden", async () => {
  for (const search of ["", "?id=s1", "?mode=solo", "?mode=party&tv=1&id=s1"]) {
    const { page, loaded } = await start(search);
    assert.equal(page.el("party").hidden, true, search);
    assert.equal(page.document.body.classList.contains("party"), false, search);
    assert.deepEqual(loaded, ["./app.js"], search);
  }
});
