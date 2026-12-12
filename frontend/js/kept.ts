// A text kept under a key in localStorage-like storage. Storage that is missing or throws just means nothing is remembered.
import type { KeyValueStorage } from "./types.js";

export interface KeptText {
  read(): string | null;
  /** Keep `value`; null forgets it. */
  write(value: string | null): void;
}

export function keptText(key: string, storage: Partial<KeyValueStorage> | undefined = globalThis.localStorage): KeptText {
  return {
    read() {
      try {
        return storage?.getItem?.(key) ?? null;
      } catch {
        return null;
      }
    },
    write(value) {
      try {
        if (value === null) storage?.removeItem?.(key);
        else storage?.setItem?.(key, value);
      } catch {
        /* not remembered */
      }
    },
  };
}
