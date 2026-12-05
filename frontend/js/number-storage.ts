// One setting kept in localStorage-like storage: a number, or text. Storage can be missing or throw (private browsing,
// blocked), and then the value only lasts for the page, so every read and write is guarded here, once.

import type { KeyValueStorage } from "./types.js";

/** The stored number, or `fallback` when absent, not a number, or storage is unavailable. */
export function readNumber(key: string, fallback: number, storage: KeyValueStorage | undefined): number {
  try {
    const raw = storage?.getItem(key);
    if (raw == null) return fallback;
    const value = Number(raw);
    return Number.isFinite(value) ? value : fallback;
  } catch {
    return fallback;
  }
}

/** Store `value`, or forget the key for 0. */
export function writeNumber(key: string, value: number, storage: KeyValueStorage | undefined): void {
  try {
    if (value) storage?.setItem(key, String(value));
    else storage?.removeItem(key);
  } catch {
    // storage unavailable: the value only lasts for this page
  }
}

/** The stored text, or null when absent or storage is unavailable. */
export function readText(key: string, storage: KeyValueStorage | undefined): string | null {
  try {
    return storage?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

/** Store `value` as it is. */
export function writeText(key: string, value: string, storage: KeyValueStorage | undefined): void {
  try {
    storage?.setItem(key, value);
  } catch {
    // storage unavailable: the value only lasts for this page
  }
}
