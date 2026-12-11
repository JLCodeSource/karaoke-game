// How the lyrics are drawn on this device: their size and their contrast, kept in the browser.
import { readChoice, writeText } from "./number-storage.js";
import type { KeyValueStorage } from "./types.js";

export const LYRIC_SIZES = ["normal", "large", "huge"] as const;
export type LyricSize = (typeof LYRIC_SIZES)[number];
export const LYRIC_CONTRASTS = ["normal", "high"] as const;
export type LyricContrast = (typeof LYRIC_CONTRASTS)[number];

const SIZE_KEY = "karaoke.lyric-size";
const CONTRAST_KEY = "karaoke.lyric-contrast";

export const loadLyricSize = (storage: KeyValueStorage | undefined = globalThis.localStorage): LyricSize => readChoice(SIZE_KEY, LYRIC_SIZES, storage) ?? LYRIC_SIZES[0];
export const saveLyricSize = (size: LyricSize, storage: KeyValueStorage | undefined = globalThis.localStorage): void => writeText(SIZE_KEY, size, storage);
export const loadLyricContrast = (storage: KeyValueStorage | undefined = globalThis.localStorage): LyricContrast => readChoice(CONTRAST_KEY, LYRIC_CONTRASTS, storage) ?? LYRIC_CONTRASTS[0];
export const saveLyricContrast = (contrast: LyricContrast, storage: KeyValueStorage | undefined = globalThis.localStorage): void => writeText(CONTRAST_KEY, contrast, storage);
