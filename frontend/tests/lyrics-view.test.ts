import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage } from "./fake-dom.ts";
import { createLyricsView } from "../js/lyrics-view.js";
import type { LyricLine } from "../js/types.js";

const word = (text: string, start: number) => ({ text, start, duration: 0.5 });
const lines: LyricLine[] = [
  { text: "la la", start: 1, end: 3, words: [word("la", 1), word("la", 2)] },
  { text: "do", start: 4, end: 5, words: [word("do", 4)] },
];

test("it renders one paragraph per line, words in spans separated by spaces, and clears the old content", () => {
  const page = installPage(["lyrics"]);
  const el = page.el("lyrics");
  el.textContent = "old";
  const view = createLyricsView(el as unknown as HTMLElement, lines);
  assert.equal(el.children.length, 2);
  assert.equal(view.lineEls.length, 2);
  assert.equal(view.timed, true);
  const first = el.children[0];
  assert.equal(first?.className, "lyric-line");
  assert.equal(first?.dataset.index, "0");
  assert.equal(first?.textContent, "la la");
  assert.equal(first?.children.length, 2);
  assert.equal(createLyricsView(el as unknown as HTMLElement, lines, { timed: false }).timed, false);
});

test("update highlights the active line and the words sung so far, scrolling the line into view", () => {
  const page = installPage(["lyrics"]);
  const el = page.el("lyrics");
  const view = createLyricsView(el as unknown as HTMLElement, lines);
  const [a, b] = el.children;
  assert.ok(a && b);
  view.update(0); // before the first line: nothing is active
  assert.equal(a.classList.contains("active"), false);
  view.update(1.2);
  assert.equal(a.classList.contains("active"), true);
  assert.deepEqual(a.scrolled, [{ block: "center", behavior: "smooth" }]);
  assert.deepEqual(a.children.map((s) => s.classList.contains("sung")), [true, false]);
  view.update(1.3); // same line, same word: no new scroll
  assert.equal(a.scrolled.length, 1);
  view.update(2.5);
  assert.deepEqual(a.children.map((s) => s.classList.contains("sung")), [true, true]);
  view.update(4.1);
  assert.equal(a.classList.contains("active"), false);
  assert.equal(b.classList.contains("active"), true);
  assert.deepEqual(b.children.map((s) => s.classList.contains("sung")), [true]);
  view.update(0); // back to the start (a seek): the line is released again
  assert.equal(b.classList.contains("active"), false);
});

test("a line whose first word has not started is active with no word sung", () => {
  const page = installPage(["lyrics"]);
  const el = page.el("lyrics");
  const late: LyricLine[] = [{ text: "x", start: 1, end: 3, words: [word("x", 2)] }];
  const view = createLyricsView(el as unknown as HTMLElement, late);
  view.update(1.5);
  assert.equal(el.children[0]?.classList.contains("active"), true);
  assert.equal(el.children[0]?.children[0]?.classList.contains("sung"), false);
});

test("no lines renders nothing and update is harmless", () => {
  const page = installPage(["lyrics"]);
  const view = createLyricsView(page.el("lyrics") as unknown as HTMLElement, []);
  view.update(5);
  assert.equal(view.lineEls.length, 0);
});

test("each line is a button the keyboard can reach", () => {
  const page = installPage(["lyrics"]);
  const view = createLyricsView(page.el("lyrics") as unknown as HTMLElement, lines);
  for (const line of view.lineEls as unknown as { attributes: Record<string, string> }[]) {
    assert.equal(line.attributes["tabindex"], "0");
    assert.equal(line.attributes["role"], "button");
    assert.equal(line.attributes["aria-pressed"], "false");
  }
});
