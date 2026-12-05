// The scene takes its colours from the page's design tokens (tokens.css), as the page's styles give them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, settle } from "./fake-dom.ts";
import { backdropPage } from "./backdrop-page.ts";

const { player, xs } = backdropPage("?id=s1", { saved: "stars", tokens: { "--scene-star-far": " #445566" } });
manualTimers();
await import("../js/app.js");
await settle();

test("the far stars are painted in the page's --scene-star-far", () => {
  player.frame();
  assert.ok(xs("#445566").length > 0);
});
