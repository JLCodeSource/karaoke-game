// The separation options a song has, for the player's selector (GET /api/v1/songs/{id}/stems, docs/api.md). The stems of
// any option can be played without making it the song's active one: the data routes take ?option=.

import { KEPT_STEMS } from "./stem-mixer.js";

export interface StemOptions {
  active: string | null;
  options: string[];
  /** Option -> the stems it kept apart (drums, bass, ...); absent from servers that predate them. */
  stems?: Record<string, string[]>;
}

export interface FetchOptions {
  base?: string;
  fetchImpl?: typeof fetch;
}

/** What the song has stems for; null when the server cannot say (the selector then stays hidden). */
export async function fetchStemOptions(songId: string, { base = "", fetchImpl = fetch }: FetchOptions = {}): Promise<StemOptions | null> {
  try {
    const res = await fetchImpl(`${base}/api/v1/songs/${encodeURIComponent(songId)}/stems`);
    return res.ok ? ((await res.json()) as StemOptions) : null;
  } catch {
    return null;
  }
}

/** The backing track and the guide vocals made with `option`. */
export function stemUrls(songId: string, option: string, base = ""): { music: string; guide: string } {
  const query = `${encodeURIComponent(songId)}?option=${encodeURIComponent(option)}`;
  return { music: `${base}/data/accompaniment/${query}`, guide: `${base}/data/vocals/${query}` };
}

/** One kept stem (drums, bass, ...) of `option`. */
export function keptStemUrl(songId: string, option: string, stem: string, base = ""): string {
  return `${base}/data/stems/${encodeURIComponent(songId)}/${encodeURIComponent(option)}/${encodeURIComponent(stem)}`;
}

/** The stems `option` kept apart, in the mixer's order. */
export function keptStemsOf(found: StemOptions | null, option: string): string[] {
  const kept = found?.stems?.[option] ?? [];
  return KEPT_STEMS.filter((name) => kept.includes(name));
}

/** An option's name as the selector shows it. */
export function describeOption(name: string): string {
  return name === "supplied" ? "Supplied with the song" : name.charAt(0).toUpperCase() + name.slice(1);
}

/**
 * Play other stems from the same moment: a new source starts at 0, so the position is put back once the music knows its
 * length, and the music carries on if it was playing (the guide follows the music's clock).
 */
export function switchStems(elements: { music: HTMLMediaElement; guide: HTMLMediaElement | null }, urls: { music: string; guide: string }): void {
  const { music, guide } = elements;
  const position = music.currentTime;
  const wasPlaying = !music.paused;
  const restore = (): void => {
    music.removeEventListener("loadedmetadata", restore);
    music.currentTime = position;
    if (wasPlaying) music.play().catch(() => {}); // a refusal to autoplay only costs the resume
  };
  music.addEventListener("loadedmetadata", restore);
  music.src = urls.music;
  if (guide) guide.src = urls.guide;
}
