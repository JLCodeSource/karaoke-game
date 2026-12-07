// Recording the singer (MediaRecorder on any MediaStream: the phone's, from karaoke-9pd, or the browser's own) and
// playing a saved take back together with the backing track.
import { ensureOk } from "./errors.js";

export interface TakeResult {
  blob: Blob;
  offsetMs: number;
}

export interface TakeRecorder {
  start(): void;
  stop(): Promise<TakeResult>;
}

export interface RecorderOptions {
  video?: boolean;
  videoBitsPerSecond?: number;
  backingStartedAt?: number | null;
  RecorderImpl?: typeof MediaRecorder;
  now?: () => number;
}

export type RecordingKind = "audio" | "video";

/** A saved take as the server lists it (karaoke_app/recordings.py's RecordingInfo). */
export interface Recording {
  recording_id: string;
  player_id: string;
  song_id: string;
  kind: RecordingKind;
  content_type: string;
  size: number;
  /** Seconds since the epoch. */
  created_at: number;
  offset_ms: number;
}

type FetchOptions = { fetchImpl?: typeof fetch };

/** The first recording type this browser can make: video/webm, video/mp4 (Safari) or audio-only equivalents. */
export function pickMimeType(video: boolean, isSupported: (type: string) => boolean | undefined = (t) => globalThis.MediaRecorder?.isTypeSupported(t)): string {
  const types = video
    ? ["video/webm;codecs=vp8,opus", "video/webm", "video/mp4"]
    : ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
  return types.find((t) => isSupported(t)) ?? "";
}

/** MediaRecorder's options: only what was chosen (undefined when nothing was, as an old browser expects). */
function recorderOptions(mimeType: string, videoBitsPerSecond: number | undefined): MediaRecorderOptions | undefined {
  const options: MediaRecorderOptions = {};
  if (mimeType) options.mimeType = mimeType;
  if (videoBitsPerSecond) options.videoBitsPerSecond = videoBitsPerSecond;
  return Object.keys(options).length > 0 ? options : undefined;
}

/**
 * Record a stream. `start()` begins; `stop()` resolves with `{blob, offsetMs}` where offsetMs is how long after
 * `backingStartedAt` (a performance.now() time) the take began, so playback can line the two up.
 */
export function createRecorder(stream: MediaStream, { video = false, videoBitsPerSecond, backingStartedAt = null, RecorderImpl = globalThis.MediaRecorder, now = () => performance.now() }: RecorderOptions = {}): TakeRecorder {
  const mimeType = pickMimeType(video, RecorderImpl?.isTypeSupported?.bind(RecorderImpl));
  const recorder = new RecorderImpl(stream, recorderOptions(mimeType, videoBitsPerSecond));
  const chunks: Blob[] = [];
  let startedAt = 0;
  recorder.ondataavailable = (e) => {
    if (e.data?.size) chunks.push(e.data);
  };
  return {
    start() {
      startedAt = now();
      recorder.start(1000);
    },
    stop() {
      return new Promise((resolve) => {
        recorder.onstop = () => {
          const type = recorder.mimeType || mimeType || (video ? "video/webm" : "audio/webm");
          const offsetMs = backingStartedAt == null ? 0 : Math.max(0, Math.round(startedAt - backingStartedAt));
          resolve({ blob: new Blob(chunks, { type }), offsetMs });
        };
        recorder.stop();
      });
    },
  };
}

const fetchDefault: typeof fetch = (input, init) => fetch(input, init);


/** Send a take as the request body, with its type (codecs and all) so it plays back the way it was made. */
function postMedia(url: string, blob: Blob, fetchImpl: typeof fetch): Promise<Response> {
  return fetchImpl(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": blob.type || "application/octet-stream" }, body: blob });
}

export async function uploadRecording(songId: string, blob: Blob, { video = false, offsetMs = 0, fetchImpl = fetchDefault }: { video?: boolean; offsetMs?: number } & FetchOptions = {}): Promise<Recording> {
  const kind: RecordingKind = video ? "video" : "audio";
  const query = new URLSearchParams({ song_id: songId, kind, offset_ms: String(offsetMs) });
  const res = await postMedia(`/api/v1/recordings?${query}`, blob, fetchImpl);
  ensureOk(res, "save the recording");
  return (await res.json()) as Recording;
}

/** The TV's video of a sung turn: the server keeps it for the turn's account, whoever is signed in on the TV. */
export async function uploadTurnVideo(entryId: string, blob: Blob, { offsetMs = 0, fetchImpl = fetchDefault }: { offsetMs?: number } & FetchOptions = {}): Promise<void> {
  ensureOk(await postMedia(`/api/v1/queue/${encodeURIComponent(entryId)}/recording?offset_ms=${offsetMs}`, blob, fetchImpl), "save the video");
}

export async function myRecordings(songId: string | undefined, { kind, fetchImpl = fetchDefault }: { kind?: RecordingKind } & FetchOptions = {}): Promise<Recording[]> {
  const params = new URLSearchParams();
  if (songId) params.set("song_id", songId);
  if (kind) params.set("kind", kind);
  const query = params.size ? `?${params}` : "";
  const res = await fetchImpl(`/api/v1/me/recordings${query}`, { credentials: "same-origin" });
  return res.ok ? ((await res.json()) as { recordings: Recording[] }).recordings : [];
}

/** A player for a recording: <video> or <audio> with the browser's controls, fetching only its length until played. */
export function mediaPlayer(kind: RecordingKind, src: string): HTMLMediaElement {
  const media = document.createElement(kind === "video" ? "video" : "audio");
  media.setAttribute("controls", "");
  media.setAttribute("preload", "metadata");
  media.src = src;
  return media;
}

/** Where one recording lives: GET plays it (Range works), DELETE removes it. Only its owner gets an answer. */
export const recordingUrl = (id: string): string => `/api/v1/recordings/${encodeURIComponent(id)}`;

export async function deleteRecording(id: string, { fetchImpl = fetchDefault }: FetchOptions = {}): Promise<void> {
  const res = await fetchImpl(recordingUrl(id), { method: "DELETE", credentials: "same-origin" });
  ensureOk(res, "delete the recording");
}

/**
 * Play a take with the backing: both start together, the take `offsetMs` after the backing began. `take` and
 * `backing` are media elements (the take may be a <video>). Returns `{play, pause, seek}`.
 */
export interface Together {
  seek(t: number): void;
  play(): Promise<void>;
  pause(): void;
}

export function playTogether(
  take: HTMLMediaElement,
  backing: HTMLMediaElement,
  offsetMs = 0,
  { setTimer = setTimeout, clearTimer = clearTimeout }: { setTimer?: typeof setTimeout; clearTimer?: typeof clearTimeout } = {},
): Together {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const offset = offsetMs / 1000;
  const seek = (t: number): void => {
    backing.currentTime = t;
    take.currentTime = Math.max(0, t - offset);
  };
  return {
    seek,
    async play() {
      clearTimer(timer);
      const ahead = offset - backing.currentTime; // seconds until the take's first moment
      await backing.play();
      if (ahead > 0) timer = setTimer(() => void take.play(), ahead * 1000);
      else {
        take.currentTime = Math.max(0, -ahead);
        await take.play();
      }
    },
    pause() {
      clearTimer(timer);
      backing.pause();
      take.pause();
    },
  };
}

/**
 * Keeps the take of one run of a song from a phone's stream: `begin` when playing starts at the top (it ignores
 * resumes and loops), `finish` at the end of the song saves it for a signed-in player, `discard` drops it.
 */
export interface TakeKeeper {
  setStream(stream: MediaStream | null): void;
  begin(songTime: number): void;
  discard(): void;
  finish(): Promise<Recording | null>;
}

export function createTakeKeeper(
  songId: string,
  signedIn: () => boolean,
  { RecorderImpl, upload = uploadRecording, now = () => performance.now() }: { RecorderImpl?: typeof MediaRecorder; upload?: typeof uploadRecording; now?: () => number } = {},
): TakeKeeper {
  let stream: MediaStream | null = null;
  let rec: { video: boolean; recorder: TakeRecorder } | null = null;
  return {
    setStream(s) {
      stream = s;
    },
    begin(songTime) {
      if (rec || !stream || !signedIn() || songTime > 1) return;
      const video = stream.getVideoTracks().length > 0;
      rec = { video, recorder: createRecorder(stream, { video, backingStartedAt: now() - songTime * 1000, ...(RecorderImpl ? { RecorderImpl } : {}), now }) };
      rec.recorder.start();
    },
    discard() {
      const old = rec;
      rec = null;
      old?.recorder.stop().catch(() => {});
    },
    async finish() {
      const old = rec;
      rec = null;
      if (!old) return null;
      try {
        const { blob, offsetMs } = await old.recorder.stop();
        return await upload(songId, blob, { video: old.video, offsetMs });
      } catch {
        return null; // the score is saved either way; a missing take is not worth an error
      }
    },
  };
}
