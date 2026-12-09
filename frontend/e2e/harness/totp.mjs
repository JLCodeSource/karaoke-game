// Authenticator codes for the seeded host (scripts/e2e_host.py makes it): RFC 6238 as the app checks them (pyotp's
// defaults: SHA-1, 30 s steps, 6 digits). A code is accepted once, so each sign-in waits for a step no worker used before.
import { createHash, createHmac } from "node:crypto";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const STEP = 30;

function base32(text) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of text.replace(/=+$/, "").toUpperCase()) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  return Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
}

/** The code for `secret` (base32) in time step `step`. */
export function totp(secret, step) {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const mac = createHmac("sha1", base32(secret)).update(counter).digest();
  const at = mac[mac.length - 1] & 0x0f;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function defaultStateFile(secret) {
  const id = createHash("sha256").update(secret).digest("hex").slice(0, 12);
  return join(tmpdir(), `karaoke-e2e-totp-${id}`);
}

function readLastStep(stateFile) {
  try {
    return Number(readFileSync(stateFile, "utf8")) || 0;
  } catch {
    return 0;
  }
}

/** Runs `body` holding a lock folder next to `stateFile`, so workers choosing a step at once take turns. */
async function locked(stateFile, sleep, body) {
  const lock = `${stateFile}.lock`;
  for (let tries = 0; ; tries++) {
    try {
      mkdirSync(lock);
      break;
    } catch (error) {
      if (error.code !== "EEXIST") throw error;
      if (tries > 100) rmSync(lock, { recursive: true, force: true }); // a worker died holding it
      await sleep(50);
    }
  }
  try {
    return await body();
  } finally {
    rmSync(lock, { recursive: true, force: true });
  }
}

/**
 * A code not used yet by any worker of this run: the last step used is kept in a file all workers share (a restarted
 * worker has no memory of its own), and a step already taken makes this wait for the next one.
 */
export async function freshCode(
  secret,
  { now = Date.now, sleep = wait, stateFile = defaultStateFile(secret) } = {},
) {
  return locked(stateFile, sleep, async () => {
    let step = Math.floor(now() / 1000 / STEP);
    const last = readLastStep(stateFile);
    if (step <= last) {
      await sleep((last + 1) * STEP * 1000 - now() + 200);
      step = last + 1;
    }
    writeFileSync(stateFile, String(step));
    return totp(secret, step);
  });
}
