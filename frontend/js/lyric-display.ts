// How the lyrics are drawn on this device: their size and their contrast, kept in the browser.
import { readText, writeText } from "./number-storage.js";
import type { KeyValueStorage } from "./types.js";

export const LYRIC_SIZES = ["normal", "large", "huge"] as const;
export type LyricSize = (typeof LYRIC_SIZES)[number];
export const LYRIC_CONTRASTS = ["normal", "high"] as const;
export type LyricContrast = (typeof LYRIC_CONTRASTS)[number];

const SIZE_KEY = "karaoke.lyric-size";
const CONTRAST_KEY = "karaoke.lyric-contrast";

/** The stored choice when it is one of `choices`, else the first (the default). */
const choice = <T extends string>(choices: readonly [T, ...T[]], key: string, storage: KeyValueStorage | undefined): T => choices.find((c) => c === readText(key, storage)) ?? choices[0];

export const loadLyricSize = (storage: KeyValueStorage | undefined = globalThis.localStorage): LyricSize => choice(LYRIC_SIZES, SIZE_KEY, storage);
export const saveLyricSize = (size: LyricSize, storage: KeyValueStorage | undefined = globalThis.localStorage): void => writeText(SIZE_KEY, size, storage);
export const loadLyricContrast = (storage: KeyValueStorage | undefined = globalThis.localStorage): LyricContrast => choice(LYRIC_CONTRASTS, CONTRAST_KEY, storage);
export const saveLyricContrast = (contrast: LyricContrast, storage: KeyValueStorage | undefined = globalThis.localStorage): void => writeText(CONTRAST_KEY, contrast, storage);
