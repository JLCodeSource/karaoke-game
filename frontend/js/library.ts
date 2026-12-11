// The song library on the player page: what to ask the server for, and how to show the answer.
// Pure functions; app.js wires them to the page. The server filters and sorts when it has the catalog; the same
// filtering is applied here too, so an older server that ignores the parameters still gives the right list.

import type { Difficulty } from "./difficulty.js";

/** One row of GET /api/v1/songs (docs/api.md). */
export interface SongSummary {
  song_id: string;
  title: string;
  artist?: string | null;
  status?: string;
  has_lyrics?: boolean | null;
  has_cover?: boolean | null;
  created_at?: number | null;
  difficulty?: Difficulty | null;
}

export interface LibraryChoice {
  q?: string;
  sort?: string;
}

export interface SongRow {
  label: string;
  playable: boolean;
  badges: string[];
}

export const SORTS: Record<string, string> = { newest: "Newest", title: "Title", artist: "Artist" };

/** Query-string parameters for GET /api/v1/songs. */
export function libraryParams({ q = "", sort = "newest" }: LibraryChoice = {}): URLSearchParams {
  const params = new URLSearchParams();
  if (q.trim()) params.set("q", q.trim());
  params.set("sort", sort in SORTS ? sort : "newest");
  return params;
}

const fold = (text: string | null | undefined): string => (text ?? "").toLocaleLowerCase().normalize("NFKD").replace(/\p{M}/gu, "");

type Named = { title: string; artist?: string | null };

/** The orders that go by a song's name, ignoring case and accents. */
export const BY_NAME: Record<string, (a: Named, b: Named) => number> = {
  title: (a, b) => fold(a.title).localeCompare(fold(b.title)),
  artist: (a, b) => fold(a.artist).localeCompare(fold(b.artist)) || fold(a.title).localeCompare(fold(b.title)),
};

/** Filter and sort a song list the way the server would (title or artist contains every word of q). */
export function applyLibrary(songs: readonly SongSummary[], { q = "", sort = "newest" }: LibraryChoice = {}): SongSummary[] {
  const words = fold(q).split(/\s+/).filter(Boolean);
  const matches = songs.filter((s) => {
    const text = `${fold(s.title)} ${fold(s.artist)}`;
    return words.every((w) => text.includes(w));
  });
  const comparers: Record<string, (a: SongSummary, b: SongSummary) => number> = {
    newest: (a, b) => (b.created_at ?? 0) - (a.created_at ?? 0),
    ...BY_NAME,
  };
  const by = comparers[sort in SORTS ? sort : "newest"] ?? comparers.newest!;
  return [...matches].sort(by);
}

/** Where the song's cover art is, or null when it has none (or the server does not say). */
export const coverUrl = (song: SongSummary, base = ""): string | null =>
  song.has_cover ? `${base}/api/v1/songs/${encodeURIComponent(song.song_id)}/cover` : null;

const STATUS_TEXT: Record<string, string> = { queued: "waiting", processing: "being prepared", failed: "failed" };

/** What one row shows: label, whether it can be played, and its badges. */
export function describeSong(song: SongSummary): SongRow {
  const badges: string[] = [];
  if (song.has_lyrics === true) badges.push("lyrics");
  if (song.has_lyrics === false) badges.push("no lyrics");
  const playable = song.status === "completed";
  if (!playable) badges.push(STATUS_TEXT[song.status ?? ""] ?? song.status ?? "unknown");
  return { label: song.artist ? `${song.title} - ${song.artist}` : song.title, playable, badges };
}

/** Call `fn` once things have been quiet for `ms` (typing in the search box). */
export function debounce<A extends unknown[]>(
  fn: (...args: A) => void,
  ms: number,
  { setTimer = setTimeout, clearTimer = clearTimeout }: { setTimer?: typeof setTimeout; clearTimer?: typeof clearTimeout } = {},
): (...args: A) => void {
  let timer: ReturnType<typeof setTimeout> | null = null;
  return (...args: A) => {
    if (timer !== null) clearTimer(timer);
    timer = setTimer(() => {
      timer = null;
      fn(...args);
    }, ms);
  };
}

/** A song's own pages: singing it, checking its notes, comparing its separations, or fixing its lyrics. */
export type SongPageName = "player" | "melody" | "lab" | "lyrics";

/** The address of one of a song's pages. */
export const songPage = (page: SongPageName, songId: string): string => `${page}.html?id=${encodeURIComponent(songId)}`;
