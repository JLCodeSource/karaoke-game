// "Find what's missing" on the library page: how far the server's job has got, and a host's buttons for it.
export interface FindRun {
  state: "running" | "cancelled" | "done";
  queued: number;
  done: number;
  found: number;
  not_found: number;
  failed: number;
  remaining: number;
  paused_until: string | null;
}

export interface FindStatus {
  online: boolean;
  run: FindRun | null;
}

export interface Controls {
  find: boolean;
  cancel: boolean;
  resume: boolean;
}

export function findMissingWords(_run: FindRun): string {
  return "";
}

export function controlsFor(_status: FindStatus, _host: boolean): Controls {
  return { find: false, cancel: false, resume: false };
}
