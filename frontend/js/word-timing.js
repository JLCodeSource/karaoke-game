// Word timing from LRCLIB for a song already in the library (POST /api/v1/songs/{id}/lrclib-words, API key).
import { describeError, responseDetail } from "./errors.js";
const defaultFetch = (input, init) => fetch(input, init);
/** Ask the server to look the song up on LRCLIB and keep its word timing. Throws an Error that says what went wrong. */
export async function fetchWordTiming(songId, apiKey, { base = "", fetchImpl = defaultFetch } = {}) {
    const key = apiKey.trim();
    if (!key)
        throw new Error("Enter the game's API key to get word timing.");
    const res = await fetchImpl(`${base}/api/v1/songs/${encodeURIComponent(songId)}/lrclib-words`, { method: "POST", headers: { "X-API-Key": key } });
    if (res.ok)
        return (await res.json());
    if (res.status === 401)
        throw new Error("That API key was not accepted.");
    if (res.status === 404)
        throw new Error("LRCLIB has no word timing for this song.");
    const detail = res.status === 503 ? await responseDetail(res) : null;
    throw new Error(detail ?? `Could not get word timing (${res.status}).`);
}
const plural = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;
/** One sentence for what a lookup stored. */
export function describeWordTiming(found) {
    const caution = found.fit === "approx" ? " - timing may be a little off" : "";
    return `Word timing found: ${plural(found.words, "word")} in ${plural(found.lines, "line")}${caution}.`;
}
/** What the page shows after pressing the button: the sentence, and whether it worked. Never throws. */
export async function wordTimingOutcome(songId, apiKey, options = {}) {
    try {
        return { ok: true, message: describeWordTiming(await fetchWordTiming(songId, apiKey, options)) };
    }
    catch (err) {
        return { ok: false, message: describeError(err) };
    }
}
