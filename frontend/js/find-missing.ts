// "Find what's missing" on the library page: how far the server's job has got (counts every device can see), and a host's
// buttons to start, cancel and resume it. The job runs on the server; the page only asks how it is going.
import { byId as $ } from "./dom.js";
import { describeError, responseDetail } from "./errors.js";
import { defaultFetch } from "./http.js";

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

const URL_PATH = "/api/v1/find-missing";
/** How often to ask while the job runs. */
const POLL_MS = 3000;

export function findMissingWords(run: FindRun): string {
  const failed = run.failed ? `, ${run.failed} failed` : "";
  if (run.state === "running") {
    const pausing = run.paused_until ? " Pausing between batches." : "";
    return `Finding what's missing: ${run.done} of ${run.queued} done, ${run.found} found${failed}, ${run.remaining} left.${pausing}`;
  }
  if (run.state === "cancelled") return `Cancelled with ${run.remaining} left: ${run.found} found${failed}.`;
  if (!run.queued) return "Nothing is missing.";
  return `Done: ${run.found} found, ${run.not_found} not found, ${run.failed} failed.`;
}

export function controlsFor({ online, run }: FindStatus, host: boolean): Controls {
  const running = run?.state === "running";
  const left = run !== null && !running && run.remaining + run.failed > 0;
  return { find: host && online && !running, cancel: host && running, resume: host && online && left };
}

export interface FindMissing {
  /** The session turned out to be a host's, or not. */
  setHost(host: boolean): void;
}

/** Show the job on the page and follow it; `finished` runs when a job this page watched ends, so the library is read again. */
export function followFindMissing(finished: () => void): FindMissing {
  let host = false;
  let status: FindStatus = { online: false, run: null };
  let timer: ReturnType<typeof setTimeout> | undefined;

  const draw = (): void => {
    const controls = controlsFor(status, host);
    $("find-missing").hidden = !controls.find;
    $("cancel-missing").hidden = !controls.cancel;
    $("resume-missing").hidden = !controls.resume;
    $("missing-bar").hidden = !status.run && !host;
    $("missing-status").textContent = status.run ? findMissingWords(status.run) : "";
  };

  const show = (next: FindStatus): void => {
    const watched = status.run?.state === "running";
    status = next;
    draw();
    clearTimeout(timer);
    timer = next.run?.state === "running" ? setTimeout(() => void read(), POLL_MS) : undefined;
    if (watched && next.run?.state !== "running") finished();
  };

  /** The server's answer, or its own reason for refusing. */
  const ask = async (path: string, method = "GET"): Promise<FindStatus> => {
    const res = await defaultFetch(path, { method, credentials: "same-origin" });
    if (!res.ok) throw new Error((await responseDetail(res)) ?? `Could not look for what is missing (${res.status})`);
    const answer = (await res.json()) as Partial<FindStatus>;
    return { online: answer.online === true, run: answer.run ?? null };
  };

  const read = async (): Promise<void> => {
    try {
      show(await ask(URL_PATH));
    } catch {
      show(status); // a failed read is not the end of the wait
    }
  };

  const press = async (path: string): Promise<void> => {
    try {
      show(await ask(path, "POST"));
    } catch (err) {
      $("missing-status").textContent = describeError(err);
    }
  };

  $("find-missing").onclick = () => void press(URL_PATH);
  $("cancel-missing").onclick = () => void press(`${URL_PATH}/cancel`);
  $("resume-missing").onclick = () => void press(`${URL_PATH}/resume`);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void read(); // another device may have started one meanwhile
  });
  void read();
  return {
    setHost(yes) {
      host = yes;
      draw();
    },
  };
}
