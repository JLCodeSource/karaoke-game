// The first-run guide's logic (welcome-page.ts draws it): which step a fresh install is at, from what the server says.
import { defaultFetch } from "./http.js";

/** GET /api/v1/first-run: booleans only. */
export interface FirstRun {
  host_exists: boolean;
  music_mounted: boolean;
  folders_chosen: boolean;
}

/** The guide's steps, in order: create the first host, sign in as one, mount music, pick folders, choose songs. */
export type Step = "host" | "sign-in" | "mount" | "pick" | "songs";

export async function getFirstRun(base = "", fetchImpl: typeof fetch = defaultFetch): Promise<FirstRun> {
  const res = await fetchImpl(`${base}/api/v1/first-run`);
  if (!res.ok) throw new Error(`Could not read the first-run state (${res.status})`);
  return (await res.json()) as FirstRun;
}

/** Where a visitor is in the guide. Folders chosen means the music is set up, whoever is looking. */
export function firstRunStep(status: FirstRun, signedInHost: boolean): Step {
  if (!status.host_exists) return "host";
  if (status.folders_chosen) return "songs";
  if (!signedInHost) return "sign-in";
  return status.music_mounted ? "pick" : "mount";
}

/**
 * Whether the library points at the guide: a fresh install, or music mounted that nobody chose folders in. An install
 * with folders, or a host who only uploads (nothing mounted), is left alone.
 */
export function needsGuide(status: FirstRun): boolean {
  return !status.host_exists || (status.music_mounted && !status.folders_chosen);
}

/** What a visitor who is not signed in as a host is told where folders are chosen, and where to go. */
export function signInPrompt(hostExists: boolean): { text: string; label: string; href: string } {
  void hostExists;
  return { text: "", label: "", href: "" };
}
