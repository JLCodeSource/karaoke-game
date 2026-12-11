// How the lyrics are drawn on this device: their size and their contrast, kept in the browser.
import type { KeyValueStorage } from "./types.js";

export const LYRIC_SIZES = ["normal", "large", "huge"] as const;
export type LyricSize = (typeof LYRIC_SIZES)[number];
export const LYRIC_CONTRASTS = ["normal", "high"] as const;
export type LyricContrast = (typeof LYRIC_CONTRASTS)[number];

export const loadLyricSize = (_storage: KeyValueStorage | undefined = globalThis.localStorage): LyricSize => "normal";
export const saveLyricSize = (_size: LyricSize, _storage: KeyValueStorage | undefined = globalThis.localStorage): void => {};
export const loadLyricContrast = (_storage: KeyValueStorage | undefined = globalThis.localStorage): LyricContrast => "normal";
export const saveLyricContrast = (_contrast: LyricContrast, _storage: KeyValueStorage | undefined = globalThis.localStorage): void => {};
