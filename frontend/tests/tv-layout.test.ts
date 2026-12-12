import { test } from "node:test";
import assert from "node:assert/strict";
import { readCss } from "./helpers.ts";

// How the TV's sidebar fits the screen is CSS, so these read the rules. The browser e2e (tv-qr-remote.spec) measures it.
const css = readCss("tv");
const SINGING = "#tv-root:has(#tv-stage:not([hidden]))";

/** The selectors of every rule that hides something while a song plays. */
const hiddenWhileSinging = [...css.matchAll(/^(.+?)\{ display: none; \}/gm)].map((m) => m[1] ?? "").filter((s) => s.startsWith(SINGING)).join(" ");

test("the sidebar's notes wait until the song is over, so the join card stays on the screen", () => {
  for (const id of ["#tv-no-host", "#tv-secure-note", "#tv-secure-switch", "#tv-remote-note", "#tv-remote-link"]) {
    assert.ok(hiddenWhileSinging.includes(id), `${id} is hidden while a song plays`);
  }
});

/** The rule for `selector` that applies while a song plays ("" when there is none). Each rule is one line of the sheet. */
const whileSinging = (selector: string): string => css.split("\n").find((line) => line.startsWith(`${SINGING} ${selector} {`)) ?? "";

test("during a song the join line sits beside the code, under its heading", () => {
  assert.ok(whileSinging("#tv-join-line").includes("grid-column: 2; grid-row: 2;"), whileSinging("#tv-join-line"));
});

test("the join line has a size of its own, so it reads from the sofa", () => {
  assert.match(css, /^#tv-join-line \{[^}]*font-size: clamp\(/m);
});

test("the host panel's link reads centred, as its buttons do", () => {
  assert.match(css, /#tv-host-panel a\.btn \{[^}]*text-align: center; align-content: center;/);
});

test("the host panel is as wide as its own text needs, so the video setting is not cut off", () => {
  assert.match(css, /^#tv-host-panel \{[^}]*max-width: min\(28em, 93vw\);/m);
});
