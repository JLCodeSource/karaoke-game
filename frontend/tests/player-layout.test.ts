import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { readCss } from "./helpers.ts";

// The page is plain HTML, so the order of the elements in the source is the order on screen.
const html = readFileSync(new URL("../player.html", import.meta.url), "utf8");
const css = readCss("player"); // the page's rules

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

/** The markup from `open` up to the first `close` after it: one group of the page, which nests no group like itself. */
function group(open: string, close: string): string {
  const start = position(open);
  const end = html.indexOf(close, start);
  assert.notEqual(end, -1, `${open} is never closed`);
  return html.slice(start, end);
}
const ids = (markup: string): string[] => [...markup.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1] ?? "");

// Design audit P3: about twenty controls of equal weight under the song, Play no easier to find than Calibrate
test("Play and the microphone lead the controls, in a row of their own: nothing else to aim past", () => {
  // design review 2: the phone's bar holds only these; the jumps and Use phone sit in the page under the lyrics
  assert.deepEqual(ids(group('<div class="controls transport"', "</div>")), ["play", "mic", "time"]);
  assert.deepEqual(ids(group('<div class="cluster transport-more"', "</div>")), ["back", "forward", "restart", "phone"]);
});

test("Music, Key and Speed share one row: what a singer changes before a song", () => {
  const row = ids(group('<div class="controls mix"', "</div>"));
  for (const id of ["music-level", "key-down", "key-up", "key-suggest", "speed"]) assert.ok(row.includes(id), `${id} is not in the row`);
  assert.ok(!row.includes("calibrate") && !row.includes("effects"), `the row holds more than it should: ${row.join(", ")}`);
});

test("the timing nudges and Calibrate are folded away in a Timing drawer", () => {
  const timing = group('<details id="timing"', "</details>");
  assert.match(timing, /<summary>Timing<\/summary>/);
  for (const id of ["lyrics-earlier", "lyrics-later", "audio-delay-less", "audio-delay-more", "calibrate"]) {
    assert.ok(ids(timing).includes(id), `${id} is not in the Timing drawer`);
  }
});

test("effects and the finer mix are folded away in a More drawer", () => {
  const more = group('<details id="more"', "</details>");
  assert.match(more, /<summary>More<\/summary>/);
  for (const id of ["effects", "effects-sound", "mix-mode", "stems", "stem-mixer", "monitor-level"]) {
    assert.ok(ids(more).includes(id), `${id} is not in the More drawer`);
  }
});

// The guide vocals were folded away in More and a singer could not find them
test("the Vocals toggle and its level are in the main controls, with Music and Key, not in More", () => {
  const row = ids(group('<div class="controls mix"', "</div>"));
  for (const id of ["guide-box", "vocals", "guide"]) assert.ok(row.includes(id), `${id} is not in the row`);
  const more = ids(group('<details id="more"', "</details>"));
  assert.ok(!more.includes("guide") && !more.includes("vocals"), "Vocals is folded away");
});

test("the Background picker is in the main controls, where a singer finds it", () => {
  assert.ok(ids(group('<div class="controls mix"', "</div>")).includes("backdrop"));
  assert.ok(!ids(group('<details id="more"', "</details>")).includes("backdrop"), "the picker is folded away");
});

test("Play is the biggest control under the song, the microphone next", () => {
  assert.match(css, /\.transport #play \{[^}]*font-size: 1\.5rem/);
  assert.match(css, /\.transport #mic \{[^}]*font-size: 1\.2rem/);
  assert.match(css, /\.transport button \{[^}]*min-height: var\(--tap\)/);
});

/** The selector list of the first rule from `from` on that hides what it names with `hidden` ("display: none"). */
function hiddenBy(from: string, hidden: string): string {
  const at = css.indexOf(from);
  assert.notEqual(at, -1, `player.css has no ${from}`);
  const end = css.indexOf(`{ ${hidden}; }`, at);
  assert.notEqual(end, -1, `nothing from ${from} on is hidden with ${hidden}`);
  return css.slice(css.lastIndexOf("}", end) + 1, end);
}

test("on the TV's frame the drawers go with the control rows: nobody there opens one", () => {
  assert.match(hiddenBy("body.tv .site-header", "display: none !important"), /body\.tv \.drawer\b/);
});

/** The declarations of the rule whose selector list is exactly `selectors`. */
function rule(selectors: string): string {
  const at = css.indexOf(`${selectors} {`);
  assert.notEqual(at, -1, `player.css has no rule for ${selectors}`);
  return css.slice(at, css.indexOf("}", at));
}

test("while singing, what was set before the song steps out of the way", () => {
  const away = hiddenBy("body.singing", "display: none");
  for (const part of ["#song-form", "#queue-box", "#song-list-box", ".drawer", "#word-timing"]) {
    assert.match(away, new RegExp(`body\\.singing ${part.replace(".", "\\.")}\\b`), `${part} still shows while singing`);
  }
  // Music, Key and Speed stay: a singer finds out mid-song that it is too high, too fast or too loud
  assert.doesNotMatch(away, /\.mix\b/);
});

test("mid-song, the singing reads at a glance: the judgement, the combo, the line being sung, your note and score", () => {
  assert.match(rule("#note-flash"), /font-size: 1\.6rem/);
  assert.match(rule("#combo-flash"), /font-size: 1\.6rem/);
  assert.match(rule(".lyric-line.active"), /font-size: 1\.8rem/);
  assert.match(rule("body.singing #pitch"), /font-size: 1\.6rem/);
  assert.match(rule("body.singing #score-box"), /color: var\(--ink\)/);
});

// The results screen: what you scored first, how, then what next, then the detail and the boards
const results = group('<section id="results"', "</section>");

test("the results open with a title and the score, its badge right under it", () => {
  assert.match(results, /^<section id="results" hidden aria-labelledby="results-title">/);
  assert.deepEqual(ids(results).slice(0, 4), ["results", "results-title", "final-score", "result-badge"]);
});

test("Sing again comes before the per-line detail and the boards, where a thumb finds it", () => {
  const order = ["judgement-tally", "combo-result", "result-detail", "again", "saved", "line-breakdown", "board-box", "leaderboard"];
  const at = order.map((id) => results.indexOf(`id="${id}"`));
  assert.ok(at.every((i) => i >= 0), `missing: ${order.filter((_, n) => at[n] === -1).join(", ")}`);
  assert.deepEqual(at, [...at].sort((a, b) => a - b), "the results run in the wrong order");
  assert.match(rule("#again"), /min-height: var\(--tap\)/);
});
