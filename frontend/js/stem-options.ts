// The separation options a song has, for the player's selector (GET /api/v1/songs/{id}/stems, docs/api.md). The stems of
// any option can be played without making it the song's active one: the data routes take ?option=.

export interface StemOptions {
  active: string | null;
  options: string[];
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

/** An option's name as the selector shows it. */
export function describeOption(name: string): string {
  return name === "supplied" ? "Supplied with the song" : name.charAt(0).toUpperCase() + name.slice(1);
}

export function switchStems(_elements: { music: HTMLMediaElement; guide: HTMLMediaElement | null }, _urls: { music: string; guide: string }): void {}
