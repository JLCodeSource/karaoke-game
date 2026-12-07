// Song entry: build the song package, upload it with progress, then follow the processing status.

import { ensureOk } from "./errors.js";
import type { SongSummary } from "./library.js";
import { fetchAllPages, type Page } from "./paging.js";

export interface ManifestInput {
  title?: unknown;
  artist?: unknown;
  language?: unknown;
  quality?: unknown;
}

export interface Manifest {
  title: string;
  artist?: string;
  language?: string;
  quality?: "fast" | "high";
}

export interface SongStatus {
  status: string;
  stages?: Record<string, string>;
  /** Each separation option's own state. */
  options?: Record<string, string>;
  /** How far along the whole job is, 0 to 100 (the upload is 5, each pipeline stage 45). */
  progress?: number;
  [field: string]: unknown;
}

export interface StageRow {
  name: string;
  label: string;
  state: string;
  mark: string;
}

const AUDIO_TYPES = [".mp3", ".flac", ".wav", ".m4a", ".ogg"];

export function hasAllowedExtension(name: string, allowed: readonly string[] = AUDIO_TYPES): boolean {
  const dot = name.lastIndexOf(".");
  return dot >= 0 && allowed.includes(name.slice(dot).toLowerCase());
}

/** manifest.json contents from the entry form's values; empty optional fields are left out. */
export function buildManifest({ title, artist, language, quality }: ManifestInput): Manifest {
  const manifest: Manifest = { title: String(title ?? "").trim() };
  if (!manifest.title) throw new Error("A title is required.");
  const optional = { artist, language };
  for (const [key, value] of Object.entries(optional) as ["artist" | "language", unknown][]) {
    const text = String(value ?? "").trim();
    if (text) manifest[key] = text;
  }
  if (quality === "fast" || quality === "high") manifest.quality = quality;
  return manifest;
}

/** The multipart body of POST /api/v1/songs. */
export function buildForm({ manifest, audio, lyrics }: { manifest: Manifest; audio: File | null | undefined; lyrics?: File | null }): FormData {
  if (!audio) throw new Error("Choose an audio file.");
  if (!hasAllowedExtension(audio.name)) throw new Error(`Audio must be one of ${AUDIO_TYPES.join(", ")}.`);
  const form = new FormData();
  form.append("manifest", new Blob([JSON.stringify(manifest)], { type: "application/json" }), "manifest.json");
  form.append("audio", audio, audio.name);
  if (lyrics) form.append("lyrics", lyrics, lyrics.name || "lyrics.json");
  return form;
}

/** Upload with progress. `onProgress(fraction)`; resolves to the response JSON, rejects with a readable message. */
export function uploadSong(
  form: FormData,
  { apiKey, base = "", onProgress = () => {}, XHR = globalThis.XMLHttpRequest }: { apiKey?: string; base?: string; onProgress?: (fraction: number) => void; XHR?: typeof XMLHttpRequest } = {},
): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const xhr = new XHR();
    xhr.open("POST", `${base}/api/v1/songs`);
    if (apiKey?.trim()) xhr.setRequestHeader("X-API-Key", apiKey); // no key: a signed-in host's session carries it
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onerror = () => reject(new Error("Network error while uploading."));
    xhr.onload = () => {
      let body: ErrorBody | null = null;
      try {
        body = JSON.parse(xhr.responseText) as ErrorBody;
      } catch {
        /* not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300 && body) return resolve(body);
      reject(new Error(errorMessage(xhr.status, body)));
    };
    xhr.send(form);
  });
}

/** The JSON an error response may carry. */
type ErrorBody = { detail?: unknown } & Record<string, unknown>;

export function errorMessage(status: number, body: ErrorBody | null): string {
  if (status === 401) return "The API key was rejected.";
  const detail = body?.detail;
  if (status === 503) return typeof detail === "string" ? detail : "The server is not accepting uploads right now.";
  if (status === 413) return typeof detail === "string" ? detail : "The file is too large.";
  if (Array.isArray(detail)) return (detail as { loc?: unknown[]; msg?: unknown }[]).map((d) => `${(d.loc ?? []).join(".")}: ${String(d.msg)}`).join("; ");
  return typeof detail === "string" ? detail : `Upload failed (${status}).`;
}

const STAGE_LABELS: Record<string, string> = { upload: "Uploaded", separation: "Separating vocals", melody: "Finding the notes", lyrics: "Lyrics" };
const STATE_MARKS: Record<string, string> = { complete: "done", processing: "working", pending: "waiting", error: "failed", none: "not supplied" };

/** [{ name, label, state, mark }] for display, in pipeline order. */
export function describeStages(status: SongStatus): StageRow[] {
  return Object.entries(status.stages ?? {}).map(([name, state]) => ({
    name,
    label: STAGE_LABELS[name] ?? name,
    state,
    mark: STATE_MARKS[state] ?? state,
  }));
}

/** The song's processing status once (GET /songs/{id}/status); throws when the server answers with an error. */
export async function fetchStatus(id: string, { base = "", fetchImpl = fetch }: { base?: string; fetchImpl?: typeof fetch } = {}): Promise<SongStatus> {
  const res = await fetchImpl(`${base}/songs/${encodeURIComponent(id)}/status`);
  if (!res.ok) throw new Error(`Status check failed (${res.status}).`);
  return (await res.json()) as SongStatus;
}

/** A song that is not ready yet, in plain words: why it failed, or which steps are still to come. */
export function explainStatus(status: SongStatus): string {
  const rows = describeStages(status);
  if (status.status === "failed") {
    const step = rows.find((row) => row.state === "error");
    const why = typeof status.error === "string" && status.error ? status.error : null;
    if (!why) return step ? `It failed while ${step.label.toLowerCase()}, and the server gave no reason.` : "It failed, and the server gave no reason.";
    return step ? `It failed while ${step.label.toLowerCase()}: ${why}.` : `It failed: ${why}.`;
  }
  const steps = rows.filter((row) => row.state !== "none").map((row) => `${row.label}: ${row.mark}.`);
  return [...steps, "It can be sung once every step is done."].join(" ");
}

/** What a refusal to retry or remove a song means (both are a host's). */
export const HOST_ONLY = "Only a host can retry or remove a song: a host signs in on the account page.";

/** Change a song as a host: queue it again from its original, or delete it. Throws what to show when refused. */
export async function changeSong(id: string, change: "retry" | "remove", fetchImpl: typeof fetch = fetch): Promise<void> {
  const url = `/api/v1/songs/${encodeURIComponent(id)}`;
  const res = await fetchImpl(change === "retry" ? `${url}/reprocess` : url, { method: change === "retry" ? "POST" : "DELETE", credentials: "same-origin" });
  if (res.status === 401 || res.status === 403) throw new Error(HOST_ONLY);
  ensureOk(res, change === "retry" ? "queue the song again" : "remove the song");
}

/** The upload's share of the whole job, as the server counts it (karaoke_app/status.py: the upload is 5 of 100). */
const UPLOAD_SHARE = 0.05;

/** How far along the whole job is, 0 to 1: the upload's share until the server answers, then the server's progress. */
export function jobProgress(status: SongStatus | null, uploaded: number): number {
  if (!status) return uploaded * UPLOAD_SHARE;
  if (status.status === "completed") return 1;
  return typeof status.progress === "number" ? status.progress / 100 : UPLOAD_SHARE;
}

/** Seconds of separating per minute of song, by quality: the benchmarked rates in shared/separation_options.py, rounded. */
const SEPARATION_SECONDS_PER_MINUTE: Record<string, number> = { fast: 8, high: 27 };

const clock = (seconds: number): string => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

/** One step's line: while it runs, how long so far and, for the separation, how long it usually takes. */
export function stepLine(row: StageRow, elapsedSeconds: number | null, quality: string): string {
  const line = `${row.label}: ${row.mark}`;
  if (row.state !== "processing") return line;
  const soFar = elapsedSeconds === null ? "" : `, ${clock(elapsedSeconds)} so far`;
  const rate = row.name === "separation" ? SEPARATION_SECONDS_PER_MINUTE[quality] : undefined;
  return `${line}${soFar}${rate ? ` (usually about ${rate} s per minute of song)` : ""}`;
}

/** Poll /songs/{id}/status until completed or failed. `onUpdate(status)` runs after each poll. */
export async function pollStatus(
  id: string,
  {
    base = "",
    fetchImpl = fetch,
    onUpdate = () => {},
    intervalMs = 2000,
    maxPolls = 900,
    sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms)),
  }: {
    base?: string;
    fetchImpl?: typeof fetch;
    onUpdate?: (status: SongStatus) => void;
    intervalMs?: number;
    maxPolls?: number;
    sleep?: (ms: number) => Promise<void>;
  } = {},
): Promise<SongStatus> {
  for (let i = 0; i < maxPolls; i++) {
    const status = await fetchStatus(id, { base, fetchImpl });
    onUpdate(status);
    if (status.status === "completed" || status.status === "failed") return status;
    await sleep(intervalMs);
  }
  throw new Error("Gave up waiting for the song to finish.");
}

export async function listSongs({ base = "", fetchImpl = fetch, params = null }: { base?: string; fetchImpl?: typeof fetch; params?: URLSearchParams | string | null } = {}): Promise<SongSummary[]> {
  const query = params && String(params) ? `?${params}` : "";
  const res = await fetchImpl(`${base}/api/v1/songs${query}`);
  if (!res.ok) throw new Error(`Could not list songs (${res.status}).`);
  return (await res.json()) as SongSummary[];
}

const SONG_PAGE_SIZE = 200;

/** One page of the catalog and how many songs match in all (X-Total-Count; without it, the page is all there is). */
async function listSongsPage(page: number, { base = "", fetchImpl = fetch, params = null }: { base?: string; fetchImpl?: typeof fetch; params?: URLSearchParams | string | null }): Promise<Page<SongSummary>> {
  const query = new URLSearchParams(params ?? "");
  query.set("limit", String(SONG_PAGE_SIZE));
  query.set("offset", String((page - 1) * SONG_PAGE_SIZE));
  const res = await fetchImpl(`${base}/api/v1/songs?${query}`);
  if (!res.ok) throw new Error(`Could not list songs (${res.status}).`);
  const items = (await res.json()) as SongSummary[];
  return { items, total: Number(res.headers.get("X-Total-Count") ?? items.length) };
}

/** Every catalog song that matches `params`, all the pages of it (the library filters what it holds, so it must hold them all). */
export async function listAllSongs(options: { base?: string; fetchImpl?: typeof fetch; params?: URLSearchParams | string | null } = {}): Promise<SongSummary[]> {
  return (await fetchAllPages((page) => listSongsPage(page, options))).items;
}
