// Your music folder (pure helpers and a fetch wrapper; music-page.js draws the page).

import { responseDetail } from "./errors.js";

/** One file of the music folder, as GET /api/v1/music lists it. */
export interface MusicFile {
  path: string;
  title: string;
  artist?: string | null;
  lyrics?: string | null;
  lyrics_from?: string | null;
  art_from?: string | null;
  album?: string | null;
  duration?: number | null;
  [field: string]: unknown;
}

/** What a lookup (POST /api/v1/music/enrich) found. */
export interface EnrichResult {
  lyrics?: { kind: string; source: string; lines: number; fit?: string; preview: string[]; has_word_sync?: boolean } | null;
  art?: { url: string; source: string } | null;
  looked_for: string[];
  [field: string]: unknown;
}

/** The music folder's listing. */
export interface MusicListing {
  configured: boolean;
  total: number;
  files: MusicFile[];
}

type FetchOptions = { base?: string; fetchImpl?: typeof fetch; apiKey?: string; host?: boolean };
const defaultFetch: typeof fetch = (input, init) => fetch(input, init);

/** 3:07 for 187.4 seconds; "" when unknown. */
export function formatDuration(seconds: number | null | undefined): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds <= 0) return "";
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** What a file already has for lyrics, in words. */
export function lyricsLabel(file: Pick<MusicFile, "lyrics" | "lyrics_from">): string {
  if (!file.lyrics) return "No lyrics";
  const kind = file.lyrics === "synced" ? "Timed lyrics" : "Lyrics, not timed";
  return file.lyrics_from ? `${kind} (${file.lyrics_from})` : kind;
}

export const artUrl = (file: Pick<MusicFile, "art_from" | "path">, base = ""): string | null => (file.art_from ? `${base}/api/v1/music/art?path=${encodeURIComponent(file.path)}` : null);

/** One line for a file: "Artist - Title" or just the title. */
export const describeFile = (file: Pick<MusicFile, "artist" | "title">): string => (file.artist ? `${file.artist} - ${file.title}` : file.title);

export async function listMusic(q = "", { base = "", fetchImpl = defaultFetch }: FetchOptions = {}): Promise<MusicListing> {
  const params = q.trim() ? `?${new URLSearchParams({ q: q.trim() })}` : "";
  const res = await fetchImpl(`${base}/api/v1/music${params}`);
  if (!res.ok) throw new Error(`Could not read the music folder (${res.status})`);
  return (await res.json()) as MusicListing;
}

/** Whether the internet could add something: timed lyrics, or a cover. */
export const needsLookup = (file: Pick<MusicFile, "lyrics" | "art_from">): boolean => file.lyrics !== "synced" || !file.art_from;

/** What a lookup found for the lyrics column, in words; null when it found no lyrics. */
export function foundLyricsLabel(result: EnrichResult | null | undefined): string | null {
  const found = result?.lyrics;
  if (!found) return null;
  const kind = found.kind === "synced" ? "Timed lyrics found" : "Lyrics found, not timed";
  const caution = found.fit === "approx" ? " - timing may be a little off" : "";
  const words = found.has_word_sync ? ", with word timing" : "";
  return `${kind} (${found.source}, ${found.lines} lines${words})${caution}`;
}

/** The API key is missing or the server did not accept it: nothing was imported, and every song would meet the same answer. */
export class KeyRefusedError extends Error {}

/** POST a JSON body to the music API and read its JSON answer; the server's own reason when it refuses. */
async function postJson<T>(path: string, body: unknown, failure: string, { base = "", fetchImpl = defaultFetch, apiKey, host }: FetchOptions): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (apiKey) headers["X-API-Key"] = apiKey;
  const res = await fetchImpl(`${base}${path}`, { method: "POST", headers, body: JSON.stringify(body) });
  if (res.status === 401 && apiKey) throw new KeyRefusedError("That API key was not accepted.");
  if (res.status === 401 && host) throw new KeyRefusedError("Sign in again as a host, or enter the game's API key.");
  if (!res.ok) {
    throw new Error((await responseDetail(res)) ?? `${failure} (${res.status})`);
  }
  return (await res.json()) as T;
}

export const enrichFile = (path: string, options: FetchOptions = {}): Promise<EnrichResult> =>
  postJson("/api/v1/music/enrich", { path }, "Lookup failed", options);

/** What an import (POST /api/v1/music/import) did with one path. */
export interface ImportResult {
  path: string;
  status: "imported" | "already_there" | "failed";
  song_id?: string | null;
  reason?: string | null;
}

/** Import songs from the music folder (an upload: it needs the game's API key, or a signed-in host's session).
 * Nothing is sent without one of them. */
export async function importSongs(paths: string[], options: FetchOptions = {}): Promise<ImportResult[]> {
  const apiKey = options.apiKey?.trim();
  if (!apiKey && !options.host) throw new KeyRefusedError("Enter the game's API key to import songs.");
  options = { ...options, apiKey };
  return (await postJson<{ results: ImportResult[] }>("/api/v1/music/import", { paths }, "Import failed", options)).results;
}

/** What happened to one song, in words. */
export function importLabel(result: ImportResult): string {
  if (result.status === "imported") return "Imported: getting it ready to sing";
  if (result.status === "already_there") return "Already in your library";
  return result.reason ? `Failed: ${result.reason}` : "Failed";
}

/** A whole run in one line: "2 imported, 1 already there, 1 failed". */
export function importSummary(results: readonly ImportResult[]): string {
  const count = (status: ImportResult["status"]) => results.filter((r) => r.status === status).length;
  const parts = (
    [
      [count("imported"), "imported"],
      [count("already_there"), "already there"],
      [count("failed"), "failed"],
    ] as const
  )
    .filter(([n]) => n > 0)
    .map(([n, words]) => `${n} ${words}`);
  return parts.length ? parts.join(", ") : "Nothing imported";
}
