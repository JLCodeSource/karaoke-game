// The music folder needs no setting: the pages that say "no folder is mounted" never send a host to .env first, and name
// MUSIC_HOST_ROOT only as the way to look somewhere other than the default Music folder.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

function hint(file: string): string {
  const html = readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
  const [, block] = /<(?:div|p)[^>]*id="(?:not-set|music-mount)"[^>]*>([\s\S]*?)<\/div>/.exec(html) ?? [];
  assert.ok(block, `${file} has a "no music folder" hint`);
  // the tags go, then any "<" left over, so the text can hold no markup at all (CodeQL: incomplete sanitization)
  return block.replace(/<[^>]+>/g, "").replace(/</g, "").replace(/\s+/g, " ").trim();
}

for (const file of ["welcome.html", "music.html"]) {
  test(`${file}: the no-folder hint points at the default Music folder before any setting`, () => {
    const text = hint(file);
    assert.match(text, /Music folder/);
    assert.match(text, /elsewhere/);
    assert.ok(text.indexOf("Music folder") < text.indexOf("MUSIC_HOST_ROOT"), "the default comes before the override");
  });
}
