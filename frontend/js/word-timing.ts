// Word timing from LRCLIB for a song already in the library (POST /api/v1/songs/{id}/lrclib-words, API key).

/** What the server stored: how many lines and words LRCLIB timed. */
export interface WordTiming {
  record_id: number | null;
  fit: string;
  lines: number;
  words: number;
}

type FetchOptions = { base?: string; fetchImpl?: typeof fetch };
const defaultFetch: typeof fetch = (input, init) => fetch(input, init);

/** Ask the server to look the song up on LRCLIB and keep its word timing. Throws an Error that says what went wrong. */
export async function fetchWordTiming(songId: string, apiKey: string, { base = "", fetchImpl = defaultFetch }: FetchOptions = {}): Promise<WordTiming> {
  const key = apiKey.trim();
  if (!key) throw new Error("Enter the game's API key to get word timing.");
  const res = await fetchImpl(`${base}/api/v1/songs/${encodeURIComponent(songId)}/lrclib-words`, { method: "POST", headers: { "X-API-Key": key } });
  if (res.ok) return (await res.json()) as WordTiming;
  if (res.status === 401) throw new Error("That API key was not accepted.");
  if (res.status === 404) throw new Error("LRCLIB has no word timing for this song.");
  const detail: unknown = await res.json().then((j: { detail?: unknown }) => j.detail, () => null);
  throw new Error(res.status === 503 && typeof detail === "string" ? detail : `Could not get word timing (${res.status}).`);
}

const plural = (n: number, noun: string): string => `${n} ${noun}${n === 1 ? "" : "s"}`;

/** One sentence for what a lookup stored. */
export function describeWordTiming(found: WordTiming): string {
  const caution = found.fit === "approx" ? " - timing may be a little off" : "";
  return `Word timing found: ${plural(found.words, "word")} in ${plural(found.lines, "line")}${caution}.`;
}

/** What the page shows after pressing the button: the sentence, and whether it worked. Never throws. */
export async function wordTimingOutcome(songId: string, apiKey: string, options: FetchOptions = {}): Promise<{ ok: boolean; message: string }> {
  try {
    return { ok: true, message: describeWordTiming(await fetchWordTiming(songId, apiKey, options)) };
  } catch (err) {
    return { ok: false, message: err instanceof Error ? err.message : String(err) };
  }
}
