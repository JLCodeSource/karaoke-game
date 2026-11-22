// Shared fakes for the player's tests.
import type { KeyValueStorage } from "../js/types.js";

/** A storage that keeps its values in a Map (also reachable as `data`). */
export function memoryStorage(initial: Record<string, string> = {}): KeyValueStorage & { data: Map<string, string> } {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => void data.set(key, value),
    removeItem: (key) => void data.delete(key),
    data,
  };
}

/** A storage whose methods do what the test gives them; the ones left out do nothing. */
export function storageWith(parts: Partial<KeyValueStorage>): KeyValueStorage {
  return { getItem: () => null, setItem: () => {}, removeItem: () => {}, ...parts };
}

/** A storage that refuses everything, like a browser with site data blocked. */
export const brokenStorage: KeyValueStorage = storageWith({
  getItem: () => {
    throw new Error("blocked");
  },
  setItem: () => {
    throw new Error("blocked");
  },
  removeItem: () => {
    throw new Error("blocked");
  },
});

/** The value, after checking it is there (for what the code under test may return null for). */
export function must<T>(value: T | null | undefined): T {
  if (value === null || value === undefined) throw new Error("expected a value");
  return value;
}
