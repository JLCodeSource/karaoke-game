// One setting kept in localStorage-like storage: a number, text, or a yes/no flag. Storage can be missing or throw (private browsing,
// blocked), and then the value only lasts for the page, so every read and write is guarded here, once.

import type { KeyValueStorage } from "./types.js";

/** The page's `localStorage` or `sessionStorage`, or null where the browser blocks it. */
export function pageStorage(kind: "localStorage" | "sessionStorage"): Storage | null {
  try {
    return globalThis[kind] ?? null;
  } catch {
    return null;
  }
}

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

/** A yes/no kept as "1" or "0"; storage that is missing or blocked just means the default. */
export function readFlag(key: string, fallback: boolean, storage: KeyValueStorage | undefined): boolean {
  const raw = readText(key, storage);
  return raw == null ? fallback : raw === "1";
}
export const writeFlag = (key: string, on: boolean, storage: KeyValueStorage | undefined): void => writeText(key, on ? "1" : "0", storage);

/** The stored text when it is one of `choices`, else null (absent, not a choice, or storage unavailable). */
export const readChoice = <T extends string>(key: string, choices: readonly T[], storage: KeyValueStorage | undefined): T | null => choices.find((c) => c === readText(key, storage)) ?? null;
