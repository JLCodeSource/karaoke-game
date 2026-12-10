// The page policy Caddy sends (ops/Caddyfile; tests/test_caddyfile.py keeps this copy equal to it), for passkeys.mjs, which
// adds it to a live game's answers: a script, style, media or socket the policy forbids then fails that test as it would
// for a player, since CSP violations are console errors.
import fs from "node:fs";
export const policy = fs.readFileSync(new URL("csp.txt", import.meta.url), "utf8").trim();
