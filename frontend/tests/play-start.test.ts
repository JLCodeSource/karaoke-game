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
  await startPlaying(search, page.document as unknown as Parameters<typeof startPlaying>[1], async (module) => (loaded.push(module), app), host);
  return { page, loaded, calls };
}

test("in party mode the party screen is shown, the page is marked for its styles, and the TV page's script runs", async () => {
  const { page, loaded } = await start("?mode=party&results=2");
  assert.equal(page.el("party").hidden, false);
  assert.equal(page.document.body.classList.contains("party"), true);
  assert.deepEqual(loaded, ["./app.js", "./tv-page.js"]);
});

test("the party screen's turns each get a fresh copy of the player's page in the stage, started on the page itself", async () => {
  const { page, calls } = await start("?mode=party");
  const player = page.el("player-page");
  await startTurn("?id=s1&tv=1");
  const first = page.el("tv-stage").children[0];
  assert.equal(first?.cloneOf, player, "a copy of the player's page, built from nodes");
  assert.equal(page.el("tv-stage").children.length, 1);
  assert.deepEqual(calls, ["stop", "start ?id=s1&tv=1 on the page"]);
  await startTurn("?id=s2&tv=1");
  const second = page.el("tv-stage").children[0];
  assert.equal(page.el("tv-stage").children.length, 1, "the last turn's page is replaced");
  assert.notEqual(second, first, "by a new copy");
  assert.equal(second?.cloneOf, player);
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
