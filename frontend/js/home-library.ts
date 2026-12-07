// The home page's library: catalog songs and music-folder files in one list (pure functions; home-page.ts draws it).
import type { SongSummary } from "./library.js";
import type { MusicFile } from "./music.js";

/** One song of the library: in the game, in your folders, or both (an imported file is both, shown once). */
export interface LibraryItem {
  key: string;
  title: string;
  artist: string | null;
  inGame: boolean;
  inFolder: boolean;
  songId: string | null;
  fileId: number | null;
  /** The catalog's processing status; null for a file that is not in the game. */
  status: string | null;
  hasLyrics: boolean;
  /** Whether the file has a pitch trace; null when nobody knows. */
  hasPitch: boolean | null;
  cover: string | null;
}

export type Where = "all" | "game" | "folders";

export interface Filters {
  where: Where;
  lyrics: boolean;
  pitch: boolean;
}

export function mergeLibrary(_songs: readonly SongSummary[], _files: readonly MusicFile[]): LibraryItem[] {
  return [];
}

export function filterItems(items: readonly LibraryItem[], _filters: Filters): LibraryItem[] {
  return [...items];
}
