// After signing in, the account page returns to the page in ?back=, but only to a page on this site: a link that
// would leave it (another host, a protocol-relative "//host" or its backslash spelling "/\host") is ignored.
import { test } from "node:test";
import assert from "node:assert/strict";
import { sameSiteBack } from "../js/back-link.ts";

const ORIGIN = "https://karaoke.example";

test("a path on this site is followed, with its query and hash", () => {
  assert.equal(sameSiteBack("/music.html?folder=2#files", ORIGIN), "/music.html?folder=2#files");
});

test("nothing, an empty value or a relative name is not followed", () => {
  for (const back of [null, "", "music.html"]) assert.equal(sameSiteBack(back, ORIGIN), null, String(back));
});

test("a link that leaves the site is not followed, however it is spelled", () => {
  for (const back of ["//other.example/x", "/\\other.example/x", "/\\/other.example", "https://other.example/", "javascript:alert(1)"]) {
    assert.equal(sameSiteBack(back, ORIGIN), null, back);
  }
});
