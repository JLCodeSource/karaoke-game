// Word timing from LRCLIB for a song already in the library (POST /api/v1/songs/{id}/lrclib-words, a signed-in host).

import { describeError, responseDetail } from "./errors.js";
import { defaultFetch } from "./http.js";
import { HOST_SESSION_REFUSED, needHost } from "./host-key.js";

/** What the server stored: how many lines and words LRCLIB timed. */
export interface WordTiming {
  record_id: number | null;
  fit: string;
  lines: number;
  words: number;
}

type FetchOptions = { base?: string; fetchImpl?: typeof fetch; host?: boolean };

/** Ask the server to look the song up on LRCLIB and keep its word timing. Throws an Error that says what went wrong. */
export async function fetchWordTiming(songId: string, { base = "", fetchImpl = defaultFetch, host = false }: FetchOptions = {}): Promise<WordTiming> {
  if (!host) throw new Error(needHost("get word timing"));
  const res = await fetchImpl(`${base}/api/v1/songs/${encodeURIComponent(songId)}/lrclib-words`, { method: "POST" });
  if (res.ok) return (await res.json()) as WordTiming;
  if (res.status === 401) throw new Error(HOST_SESSION_REFUSED);
  if (res.status === 404) throw new Error("LRCLIB has no word timing for this song.");
  const detail = res.status === 503 ? await responseDetail(res) : null;
  throw new Error(detail ?? `Could not get word timing (${res.status}).`);
}

const plural = (n: number, noun: string): string => `${n} ${noun}${n === 1 ? "" : "s"}`;

/** One sentence for what a lookup stored. */
export function describeWordTiming(found: WordTiming): string {
  const caution = found.fit === "approx" ? " - timing may be a little off" : "";
  return `Word timing found: ${plural(found.words, "word")} in ${plural(found.lines, "line")}${caution}.`;
}

/** What the page shows after pressing the button: the sentence, and whether it worked. Never throws. */
export async function wordTimingOutcome(songId: string, options: FetchOptions = {}): Promise<{ ok: boolean; message: string }> {
  try {
    return { ok: true, message: describeWordTiming(await fetchWordTiming(songId, options)) };
  } catch (err) {
    return { ok: false, message: describeError(err) };
  }
}
