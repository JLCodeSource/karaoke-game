import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

// The API key is for scripts and the API only: no page asks for it, keeps it, or sends it (docs/security/hosts.md).
const FRONTEND = new URL("..", import.meta.url);
const read = (dir: string, name: string): string => readFileSync(new URL(`${dir}/${name}`, FRONTEND), "utf8");
const pages = readdirSync(FRONTEND).filter((f) => f.endsWith(".html"));
const sources = readdirSync(new URL("js/", FRONTEND)).filter((f) => f.endsWith(".ts"));

test("no page has a field for the API key", () => {
  const withField = pages.filter((p) => /id="(api-key|import-key|word-timing-key)"|aria-label="API key"|KARAOKE_API_KEY/.test(read(".", p)));
  assert.deepEqual(withField, []);
});

test("no script keeps the key in the browser or sends it", () => {
  const offenders = sources.filter((s) => /KEY_STORE|hideKeyForHost|X-API-Key|keyHeader|apiKey/.test(read("js", s)));
  assert.deepEqual(offenders, []);
});
