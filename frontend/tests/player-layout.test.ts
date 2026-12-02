import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// The page is plain HTML, so the order of the elements in the source is the order on screen.
const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
const css = readFileSync(new URL("../css/player.css", import.meta.url), "utf8"); // the page's rules

function position(marker: string): number {
  const at = html.indexOf(marker);
  assert.notEqual(at, -1, `${marker} is missing from player.html`);
  return at;
}

test("the player page runs piano roll, lyrics, controls, the rest, then the phone link", () => {
  const order = [
    'id="roll"',
    'id="lyrics"',
    'id="play"',
    'id="mic"',
    'id="music-level"',
    'id="speed"',
    'id="score-box"',
    'id="results"',
    'id="phone-box"',
  ].map(position);
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
});

test("the lyrics sit directly under the piano roll, before any control", () => {
  const stageEnd = position('id="line-flash"');
  const between = html.slice(stageEnd, position('id="lyrics"'));
  assert.doesNotMatch(between, /<button|<input|<select/);
});

test("the phone link is the last thing in the player", () => {
  const phone = position('id="phone-box"');
  const after = html.slice(phone, position("</section>\n</main>"));
  assert.doesNotMatch(after, /<button|id="results"|id="score-box"/);
});

test("nothing forces the page wider than a phone", () => {
  assert.match(html, /name="viewport" content="width=device-width/);
  assert.match(css, /#roll \{ width: 100%/);
  assert.doesNotMatch(css, /min-width:\s*\d{3,}px/);
});
