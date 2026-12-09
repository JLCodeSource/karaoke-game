import { describeError } from "./errors.js";
import { SCAN_POLL_MS, scanLabel, scanStatus, type ScanJob } from "./music.js";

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

/** Show a scan's progress, look at it again soon while it runs, and hand it over when it ends. */
export function followScan(job: ScanJob, follower: ScanFollower): void {
  follower.status(scanLabel(job));
  if (job.state !== "running") {
    follower.done(job);
    return;
  }
  const again = (): void => void pollScan(job.job_id, follower);
  if (follower.schedule) follower.schedule(again, SCAN_POLL_MS);
  else setTimeout(again, SCAN_POLL_MS);
}

async function pollScan(jobId: string, follower: ScanFollower): Promise<void> {
  try {
    followScan(await scanStatus(jobId, follower.fetchImpl ? { fetchImpl: follower.fetchImpl } : {}), follower);
  } catch (err) {
    follower.status(describeError(err));
  }
}
