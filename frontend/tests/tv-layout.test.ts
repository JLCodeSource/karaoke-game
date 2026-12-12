import { test } from "node:test";
import assert from "node:assert/strict";
import { readCss } from "./helpers.ts";

// How the TV's sidebar fits the screen is CSS, so these read the rules. The browser e2e (tv-qr-remote.spec) measures it.
const css = readCss("tv");
const SINGING = "#tv-root:has(#tv-stage:not([hidden]))";

/** The rule whose line starts with `selector` ("" when there is none). Each rule is one line of the sheet. */
const rule = (selector: string): string => css.split("\n").find((line) => line.startsWith(`${selector} {`)) ?? "";

/** The selectors of every rule that hides something while a song plays. */
const hiddenWhileSinging = [...css.matchAll(/^(.+?)\{ display: none; \}/gm)].map((m) => m[1] ?? "").filter((s) => s.startsWith(SINGING)).join(" ");

test("the sidebar's notes wait until the song is over, so the join card stays on the screen", () => {
  for (const id of ["#tv-no-host", "#tv-secure-note", "#tv-secure-switch", "#tv-remote-note", "#tv-remote-link"]) {
    assert.ok(hiddenWhileSinging.includes(id), `${id} is hidden while a song plays`);
  }
});

test("during a song the join line sits beside the code, under its heading", () => {
  assert.match(rule(`${SINGING} #tv-join-line`), /grid-column: 2; grid-row: 2;/);
});

test("the join line has a size of its own, so it reads from the sofa", () => {
  assert.match(rule("#tv-join-line"), /font-size: clamp\(/);
});

test("the host panel's link reads centred, as its buttons do", () => {
  assert.match(rule("#tv-host-panel a.btn"), /text-align: center; align-content: center;/);
});

test("the host panel is as wide as its own text needs, so the video setting is not cut off", () => {
  assert.match(rule("#tv-host-panel"), /max-width: min\(28em, 93vw\);/);
});
