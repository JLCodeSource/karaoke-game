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

/** A song as the player uses it (the API client turns GET /songs/{id} into this). */
export interface Song {
  id: string;
  title: string;
  artist: string | null;
  notes: Note[];
  lyricsTimed: boolean;
  lines: LyricLine[];
  audioUrl: string;
  vocalUrl: string | null;
  lyricOffset: number;
  /** Where the song's cover art is, when it has some (cover_url). */
  coverUrl: string | null;
  /** The lyrics were timed against the vocals (lyrics_aligned). */
  lyricsAligned: boolean;
  /** Why the song has no lyrics, when a lookup found none (lyrics_status / lyrics_reason); else null. */
  lyricsMissing: string | null;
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
