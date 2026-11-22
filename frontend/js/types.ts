// The player's shared data shapes (mirror docs/api.md; the API client turns the payload into these).

/** One melody note: MIDI pitch, start and length in seconds. */
export interface Note {
  pitch: number;
  start: number;
  duration: number;
}

/** A lyric line as the player shows it, in seconds of song time. */
export interface Line {
  text: string;
  start: number;
  end: number;
}

/** A timed word of the lyrics. */
export interface Word {
  text: string;
  start: number;
  duration: number;
}

/** A displayed lyric line together with its words. */
export interface LyricLine extends Line {
  words: Word[];
}

/** The part of Storage the player uses, so tests can pass a plain object. */
export type KeyValueStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
