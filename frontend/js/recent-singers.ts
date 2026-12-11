// The names that have signed in on this phone, so the next singer can tap theirs instead of typing it. Names only: a
// password is never kept, and a tap signs nobody in.
import { readText, writeText } from "./number-storage.js";
import type { KeyValueStorage } from "./types.js";

const KEY = "phone-singers";
const MOST = 5;

/** The page's `localStorage`, or undefined where the browser blocks it. */
function storage(): KeyValueStorage | undefined {
  try {
    return globalThis.localStorage;
  } catch {
    return undefined;
  }
}

/** The latest first. */
export function recentSingers(): string[] {
  try {
    const kept: unknown = JSON.parse(readText(KEY, storage()) ?? "[]");
    return Array.isArray(kept) ? kept.filter((name): name is string => typeof name === "string").slice(0, MOST) : [];
  } catch {
    return [];
  }
}

/** Put `name` at the front, once however it was typed before. */
export function rememberSinger(name: string): void {
  const others = recentSingers().filter((kept) => kept.toLowerCase() !== name.toLowerCase());
  writeText(KEY, JSON.stringify([name, ...others].slice(0, MOST)), storage());
}

export const forgetSingers = (): void => writeText(KEY, "[]", storage());
