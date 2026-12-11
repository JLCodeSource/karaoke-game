// Where the singer's video sits on the TV is CSS, so these read the rules.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = (name: string): string => readFileSync(new URL(`../css/${name}`, import.meta.url), "utf8");
const tv = css("tv.css");

/** The declarations of the rule with this selector. */
const rule = (sheet: string, selector: string): string => sheet.split("\n").find((line) => line.startsWith(`${selector} {`)) ?? "";

test("the video box sits over the top left of the song, on the notes already sung", () => {
  const box = rule(tv, '#tv-root[data-video="box"] #tv-video-box');
  assert.match(box, /grid-column: 1;/);
  assert.match(box, /align-self: start;/);
  assert.match(box, /justify-self: start;/);
  assert.match(box, /z-index: 1;/);
  const width = Number(/width: min\((\d+)%/.exec(box)?.[1]);
  assert.ok(width > 0 && width < 25, `it stays left of the playhead, a quarter of the way along (${width}%)`);
});

test("the video box takes no width from the song", () => {
  assert.equal(rule(tv, '#tv-root[data-video="box"] main'), "");
});

test("the combo burst moves clear of the video box on the TV", () => {
  assert.match(rule(css("player.css"), "body.tv #combo-flash"), /left: 2[6-9]%;/);
});
