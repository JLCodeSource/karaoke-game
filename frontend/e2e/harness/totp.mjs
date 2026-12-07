// Authenticator codes for the seeded host (scripts/e2e_host.py makes it): RFC 6238 as the app checks them (pyotp's
// defaults: SHA-1, 30 s steps, 6 digits). A code is accepted once, so each sign-in waits for a step not used before.
import { createHmac } from "node:crypto";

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

let lastStep = 0;
/** A code not used yet in this run: waits for the next step when this one's code was taken. */
export async function freshCode(secret) {
  let step = Math.floor(Date.now() / 1000 / STEP);
  if (step <= lastStep) {
    await new Promise((resolve) => setTimeout(resolve, ((lastStep + 1) * STEP * 1000) - Date.now() + 200));
    step = lastStep + 1;
  }
  lastStep = step;
  return totp(secret, step);
}
