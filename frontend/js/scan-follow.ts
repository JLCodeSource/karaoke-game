import type { ScanJob } from "./music.js";

/** What a page does with a scan it follows. */
export interface ScanFollower {
  /** Show a line of progress (or an error). */
  status(text: string): void;
  /** The scan ended (done or failed): show what it found. */
  done(job: ScanJob): void;
  fetchImpl?: typeof fetch;
  /** Runs `again` after `ms` (default: a timer). */
  schedule?(again: () => void, ms: number): void;
}

export function followScan(_job: ScanJob, _follower: ScanFollower): void {}
