// Each mode of the playing page has a way to the other.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = (name: string): string => readFileSync(new URL(`../${name}`, import.meta.url), "utf8");

test("the solo player's heading links to party mode", () => {
  assert.match(/<h1>.*<\/h1>/.exec(page("player.html"))?.[0] ?? "", /<a id="party-mode"[^>]* href="tv\.html">Party mode<\/a>/);
});

test("the party screen's header carries no mode link: a host leaves from the panel", () => {
  const party = page("player.html").split('id="party"')[1] ?? "";
  assert.doesNotMatch(/<header>[\s\S]*?<\/header>/.exec(party)?.[0] ?? "", /<a /);
});
