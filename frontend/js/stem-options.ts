// The separation options a song has, for the player's selector.
export interface StemOptions {
  active: string | null;
  options: string[];
}
export interface FetchOptions {
  base?: string;
  fetchImpl?: typeof fetch;
}
export async function fetchStemOptions(_songId: string, _options: FetchOptions = {}): Promise<StemOptions | null> {
  return { active: null, options: [] };
}
export function stemUrls(_songId: string, _option: string, _base = ""): { music: string; guide: string } {
  return { music: "", guide: "" };
}
export function describeOption(_name: string): string {
  return "";
}
