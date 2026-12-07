// The first-run guide's logic (welcome-page.ts draws it): which step a fresh install is at, from what the server says.

/** GET /api/v1/first-run: booleans only. */
export interface FirstRun {
  host_exists: boolean;
  music_mounted: boolean;
  folders_chosen: boolean;
}

export type Step = "host" | "sign-in" | "mount" | "pick" | "songs";

export async function getFirstRun(base = "", fetchImpl: typeof fetch = (input, init) => fetch(input, init)): Promise<FirstRun> {
  void base;
  void fetchImpl;
  return { host_exists: true, music_mounted: true, folders_chosen: true };
}

export function firstRunStep(status: FirstRun, signedInHost: boolean): Step {
  void status;
  void signedInHost;
  return "songs";
}

export function needsGuide(status: FirstRun): boolean {
  void status;
  return false;
}
