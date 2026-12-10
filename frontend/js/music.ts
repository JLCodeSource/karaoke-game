// Your music folder (pure helpers and a fetch wrapper; music-page.js draws the page).

import { describeError, responseDetail } from "./errors.js";
import { defaultFetch } from "./http.js";
import { HOST_SESSION_REFUSED, needHost, showNeedHost } from "./host-key.js";
import { fetchAllPages, PAGE_SIZE } from "./paging.js";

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

type FetchOptions = { base?: string; fetchImpl?: typeof fetch; host?: boolean };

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

/** The indexed files (GET /api/v1/music/files), each named by its path in the music root: what the art and lookup routes take. */
export async function listMusic(q = "", { base = "", fetchImpl = defaultFetch }: FetchOptions = {}, page = 1): Promise<MusicListing> {
  const params = new URLSearchParams();
  if (q.trim()) params.set("q", q.trim());
  params.set("page_size", String(PAGE_SIZE));
  if (page > 1) params.set("page", String(page));
  const res = await fetchImpl(`${base}/api/v1/music/files?${params}`);
  if (!res.ok) throw new Error(`Could not read the music folder (${res.status})`);
  const listing = (await res.json()) as MusicListing;
  return { ...listing, files: listing.files.map((f) => ({ ...f, path: String(f.root_path ?? f.path), lyrics_from: (f.lyrics_source ?? f.lyrics_from) as string | null | undefined })) };
}

/** Every indexed file that matches, all the pages of it (the library filters what it holds, so it must hold them all). */
export async function listAllMusic(q = "", options: FetchOptions = {}): Promise<MusicListing> {
  let first: MusicListing | undefined;
  const { items } = await fetchAllPages(async (page) => {
    const listing = await listMusic(q, options, page);
    first ??= listing;
    return { items: listing.files, total: listing.total };
  });
  return { ...first!, files: items };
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

/** There is no host session, or the server did not accept it: nothing was imported, and every song would meet the same answer. */
export class HostRequiredError extends Error {}

/** Say in `el` why an import stopped: a missing host session gets the sign-in link, anything else its own words. */
export function showImportFailure(el: HTMLElement, err: unknown): void {
  if (err instanceof HostRequiredError) showNeedHost(el, err.message);
  else el.textContent = describeError(err);
}

/** POST a JSON body to the music API and read its JSON answer; the server's own reason when it refuses. */
async function postJson<T>(path: string, body: unknown, failure: string, { base = "", fetchImpl = defaultFetch, host }: FetchOptions): Promise<T> {
  const res = await sendJson("POST", path, body, failure, { base, fetchImpl }, [401]);
  if (res.status === 401 && host) throw new HostRequiredError(HOST_SESSION_REFUSED);
  if (!res.ok) throw new Error((await responseDetail(res)) ?? `${failure} (${res.status})`); // a 401 without a host session
  return (await res.json()) as T;
}

export const enrichFile = (path: string, options: FetchOptions = {}): Promise<EnrichResult> =>
  postJson("/api/v1/music/enrich", { path }, "Lookup failed", options);

/** What an import (POST /api/v1/music/files/import) did with one indexed file. */
export interface ImportResult {
  file_id?: number;
  path: string;
  status: "imported" | "already_there" | "failed";
  song_id?: string | null;
  reason?: string | null;
}

/** Import indexed files by id (an upload: it needs a signed-in host's session). Nothing is sent without one. */
export async function importSongs(ids: readonly number[], options: FetchOptions = {}): Promise<ImportResult[]> {
  if (!options.host) throw new HostRequiredError(needHost("import songs"));
  return (await postJson<{ results: ImportResult[] }>("/api/v1/music/files/import", { ids }, "Import failed", options)).results;
}

/** Import one indexed file. A missing or refused host session is thrown (HostRequiredError: every other file would meet the same
 * answer); any other trouble is that file's own failed result, named by `path`. */
export async function importOneSong(id: number, path: string, options: FetchOptions = {}): Promise<ImportResult> {
  try {
    return (await importSongs([id], options))[0] ?? { path, status: "failed", reason: "The server gave no answer" };
  } catch (err) {
    if (err instanceof HostRequiredError) throw err;
    return { path, status: "failed", reason: describeError(err) };
  }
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

/** A folder the host added, as GET /api/v1/music/folders lists it. */
export interface MusicFolder {
  folder_id: number;
  path: string;
  label: string;
  added_by: string;
  created_at: string;
  last_scan_at: string | null;
  scan_status: "never" | "scanning" | "done" | "failed";
  file_count: number;
}

/** The subfolders of a folder under the music root (GET /api/v1/music/browse). */
export interface Browsing {
  path: string;
  parent: string | null;
  folders: { name: string; path: string }[];
}

/** A background scan (POST /api/v1/music/scan, GET /api/v1/music/scan/{id}). */
export interface ScanJob {
  job_id: string;
  state: "running" | "done" | "failed";
  total: number;
  processed: number;
  counts: { added: number; updated: number; unchanged: number; removed: number };
  error?: string | null;
}

/** One request to the music API; the server's own reason when it refuses, except for the statuses in ``accept``. */
async function sendJson(method: string, path: string, body: unknown, failure: string, { base = "", fetchImpl = defaultFetch }: FetchOptions, accept: number[] = []): Promise<Response> {
  const init: RequestInit = { method };
  if (body !== undefined) Object.assign(init, { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const res = await fetchImpl(`${base}${path}`, init);
  if (!res.ok && !accept.includes(res.status)) throw new Error((await responseDetail(res)) ?? `${failure} (${res.status})`);
  return res;
}

const json = async <T>(res: Response): Promise<T> => (await res.json()) as T;

export const listFolders = async (options: FetchOptions = {}): Promise<{ configured: boolean; folders: MusicFolder[] }> =>
  json(await sendJson("GET", "/api/v1/music/folders", undefined, "Could not read the folders", options));

export const browseFolders = async (path?: string, options: FetchOptions = {}): Promise<Browsing> =>
  json(await sendJson("GET", `/api/v1/music/browse${path === undefined ? "" : `?${new URLSearchParams({ path })}`}`, undefined, "Could not browse", options));

export const addFolder = async (path: string, label?: string, options: FetchOptions = {}): Promise<MusicFolder> =>
  json(await sendJson("POST", "/api/v1/music/folders", label ? { path, label } : { path }, "Could not add the folder", options));

export const removeFolder = async (id: number, options: FetchOptions = {}): Promise<void> => {
  await sendJson("DELETE", `/api/v1/music/folders/${id}`, undefined, "Could not remove the folder", options);
};

/** Start a scan of one folder (or all); when one is already running, that job. */
export const startScan = async (folderId?: number, options: FetchOptions = {}): Promise<ScanJob> =>
  json(await sendJson("POST", "/api/v1/music/scan", folderId === undefined ? {} : { folder_id: folderId }, "Could not start the scan", options, [409]));

/** How long a page waits between two looks at a running scan. */
export const SCAN_POLL_MS = 1000;

export const scanStatus = async (jobId: string, options: FetchOptions = {}): Promise<ScanJob> =>
  json(await sendJson("GET", `/api/v1/music/scan/${encodeURIComponent(jobId)}`, undefined, "Could not read the scan", options));

const plural = (n: number, word: string): string => `${n} ${word}${n === 1 ? "" : "s"}`;

/** A scan in words: its progress while it runs, what it did when it is done. */
export function scanLabel(job: ScanJob): string {
  if (job.state === "failed") return `Scan failed: ${job.error ?? "unknown error"}`;
  if (job.state === "running") return job.total ? `Scanning: ${job.processed} of ${job.total} files…` : "Scanning…";
  const { added, updated, removed, unchanged } = job.counts;
  const changes = [added && `${added} new`, updated && `${updated} changed`, removed && `${removed} gone`].filter(Boolean);
  return `Scan finished: ${changes.length ? changes.join(", ") : "nothing new"}, ${unchanged} unchanged`;
}

/** A folder in one line: its name and what the index holds for it. */
export function folderLabel(folder: MusicFolder): string {
  if (folder.scan_status === "never") return `${folder.label}: not scanned yet`;
  if (folder.scan_status === "scanning") return `${folder.label}: scanning…`;
  if (folder.scan_status === "failed") return `${folder.label}: the last scan failed (${plural(folder.file_count, "file")} from before)`;
  return `${folder.label}: ${plural(folder.file_count, "file")}`;
}

/** What one lookup request (POST /api/v1/music/lookup) did: files asked about, files that got lyrics, files still waiting. */
export interface LookupBatch {
  checked: number;
  found: number;
  remaining: number;
  /** Files LRCLIB could not be asked about (a failure, not "no lyrics"); absent from older servers. */
  failed?: number;
}

export interface LookupTotals {
  checked: number;
  found: number;
  failed: number;
  remaining: number;
  /** done: nothing remains; stopped: the host pressed Stop; failures: a batch failed and found nothing; stalled: a batch checked nothing. */
  ended: "done" | "stopped" | "failures" | "stalled";
}

/** Ask LRCLIB about one batch of folder files that lack timed lyrics (a host's request; the server answers 503 when online lookups are off). */
export const lookupLyrics = (scope: { folderId?: number; limit?: number }, options: FetchOptions = {}): Promise<LookupBatch> => {
  // JSON leaves out what is undefined: no folder means every folder, no limit the server's own
  return postJson("/api/v1/music/lookup", { folder_id: scope.folderId, limit: scope.limit }, "Lyrics lookup failed", options);
};

/** Ask batch after batch, adding up the answers, until nothing remains, Stop is pressed, a batch fails everywhere or checks nothing. */
export async function runLookup(
  next: () => Promise<LookupBatch>,
  { stopped = () => false, onProgress }: { stopped?: () => boolean; onProgress?: (totals: LookupTotals) => void } = {},
): Promise<LookupTotals> {
  const totals: LookupTotals = { checked: 0, found: 0, failed: 0, remaining: 0, ended: "done" };
  for (;;) {
    const batch = await next();
    const failed = batch.failed ?? 0;
    totals.checked += batch.checked;
    totals.found += batch.found;
    totals.failed += failed;
    totals.remaining = batch.remaining;
    onProgress?.({ ...totals });
    if (batch.remaining === 0) return totals;
    const ended = stopped() ? "stopped" : failed > 0 && batch.found === 0 ? "failures" : batch.checked === 0 ? "stalled" : null;
    if (ended) return { ...totals, ended };
  }
}

/** One candidate name for a file whose tags hold a placeholder (GET /api/v1/music/files/{id}/names). */
export interface NameCandidate {
  title: string;
  artist: string;
  source: "cue" | "playlist" | "folder" | "fingerprint";
  score: number;
  length: number | null;
}

/** The candidates, and what the host may do with them. */
export interface NameCandidates {
  candidates: NameCandidate[];
  online: boolean;
  lookup_failed: boolean;
  can_rename: boolean;
}

export const nameCandidates = async (id: number, options: FetchOptions = {}): Promise<NameCandidates> =>
  json(await sendJson("GET", `/api/v1/music/files/${id}/names`, undefined, "Could not look for the name", options));

/** Keep a chosen name for an indexed file; `rename` also renames the file on disk (the folder must be mounted read-write). */
export const chooseName = (id: number, { title, artist, rename = false }: { title: string; artist: string; rename?: boolean }, options: FetchOptions = {}): Promise<MusicFile> =>
  postJson(`/api/v1/music/files/${id}/name`, { title, artist, rename }, "Could not keep the name", options);

/** Rename a file back to the name it had before the game renamed it. */
export const undoRename = (id: number, options: FetchOptions = {}): Promise<MusicFile> =>
  postJson(`/api/v1/music/files/${id}/name/undo`, undefined, "Could not undo the rename", options);
