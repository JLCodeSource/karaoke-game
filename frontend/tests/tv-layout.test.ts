import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// How the TV's sidebar fits the screen is CSS, so these read the rules. The browser e2e (tv-qr-remote.spec) measures it.
const css = readFileSync(new URL("../css/tv.css", import.meta.url), "utf8");
const SINGING = "#tv-root:has(#tv-frame:not([hidden]))";

/** The selectors of every rule that hides something while a song plays. */
const hiddenWhileSinging = [...css.matchAll(/^(.+?)\{ display: none; \}/gm)].map((m) => m[1] ?? "").filter((s) => s.startsWith(SINGING)).join(" ");

test("the sidebar's notes wait until the song is over, so the join card stays on the screen", () => {
  for (const id of ["#tv-no-host", "#tv-secure-note", "#tv-secure-switch", "#tv-remote-note", "#tv-remote-link"]) {
    assert.ok(hiddenWhileSinging.includes(id), `${id} is hidden while a song plays`);
  }
});
