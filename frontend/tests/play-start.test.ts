// player.html is two pages in one: it starts the party screen or the player, by its address.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installDeclaredPage } from "./fake-dom.ts";
import { startPlaying } from "../js/play-start.js";
import { startTurn, stopTurn } from "../js/party-player.js";

const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");

async function start(search: string) {
  const page = installDeclaredPage(html);
  const loaded: string[] = [];
  const calls: string[] = [];
  const host = {};
  const app = {
    startPlayer: async (query: string, onPage: object) => void calls.push(`start ${query} ${onPage === host ? "on the page" : "elsewhere"}`),
    stopPlayer: async () => void calls.push("stop"),
  };
  await startPlaying(search, page.document, async (module) => (loaded.push(module), app), host);
  return { page, loaded, calls };
}

test("in party mode the party screen is shown, the page is marked for its styles, and the TV page's script runs", async () => {
  const { page, loaded } = await start("?mode=party&results=2");
  assert.equal(page.el("party").hidden, false);
  assert.equal(page.document.body.classList.contains("party"), true);
  assert.deepEqual(loaded, ["./app.js", "./tv-page.js"]);
});

test("the party screen's turns each get a fresh player in its stage, started on the page itself", async () => {
  const { page, calls } = await start("?mode=party");
  const player = page.el("player-page");
  const markup = player.innerHTML;
  await startTurn("?id=s1&tv=1");
  assert.equal(page.el("tv-stage").innerHTML, `<main>${markup}</main>`, "the player's page is in the stage, and not also on the page");
  assert.deepEqual(calls, ["stop", "start ?id=s1&tv=1 on the page"]);
  await stopTurn();
  assert.equal(calls.at(-1), "stop");
});

test("the player starts and leaves the party screen hidden", async () => {
  for (const search of ["", "?id=s1", "?mode=solo"]) {
    const { page, loaded } = await start(search);
    assert.equal(page.el("party").hidden, true, search);
    assert.equal(page.document.body.classList.contains("party"), false, search);
    assert.deepEqual(loaded, ["./app.js"], search);
  }
});
