// The first-run guide (welcome.html): from a fresh install to the first song. The server says where the install is
// (GET /api/v1/first-run, and who this browser is signed in as); nothing is kept in the browser.
import { isHost } from "./account.js";
import { byId as $, make } from "./dom.js";
import { describeError } from "./errors.js";
import { firstRunStep, getFirstRun, type Step } from "./first-run.js";
import { addFolder, browseFolders, SCAN_POLL_MS, scanLabel, scanStatus, startScan, type ScanJob } from "./music.js";

/** The guide's stages in order: the host account, the music, the songs, singing. */
const STAGES = ["host", "music", "songs", "sing"] as const;
/** For each step: the stage it is in, and the one panel it shows. */
const AT: Record<Step, { stage: number; panel: string }> = {
  host: { stage: 0, panel: "host-new" },
  "sign-in": { stage: 0, panel: "host-signin" },
  mount: { stage: 1, panel: "music-mount" },
  pick: { stage: 1, panel: "music-pick" },
  songs: { stage: 2, panel: "songs-go" },
};
const PANELS = ["host-new", "host-signin", "music-mount", "music-pick", "songs-go"];
const EMPTY =
  "The music folder has no folders in it. By default it is your Music folder: put your music there, or, to look " +
  "elsewhere, set MUSIC_HOST_ROOT in .env and restart the game. You can still add the whole music folder.";

/** What the last scan found, kept for the hand-over panel (the guide draws itself again when a scan ends). */
let lastScan = "";

function draw(step: Step): void {
  const { stage, panel } = AT[step];
  STAGES.forEach((name, i) => {
    const item = $(`step-${name}`);
    item.dataset["state"] = i < stage ? "done" : i === stage ? "current" : "todo";
    if (i === stage) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  });
  for (const id of PANELS) $(id).hidden = id !== panel;
  $("songs-note").textContent = lastScan;
}

const pickStatus = (text: string): void => void ($("pick-status").textContent = text);

function followScan(job: ScanJob): void {
  pickStatus(scanLabel(job));
  if (job.state === "running") {
    setTimeout(() => void pollScan(job.job_id), SCAN_POLL_MS);
    return;
  }
  lastScan = scanLabel(job);
  void showGuide();
}

async function pollScan(jobId: string): Promise<void> {
  try {
    followScan(await scanStatus(jobId));
  } catch (err) {
    pickStatus(describeError(err));
  }
}

/** Add the folder (the music root is "."), then scan it. */
async function choose(path: string): Promise<void> {
  pickStatus("Adding the folder…");
  try {
    const added = await addFolder(path);
    followScan(await startScan(added.folder_id));
  } catch (err) {
    pickStatus(describeError(err));
  }
}

async function showChoices(): Promise<void> {
  try {
    const { folders } = await browseFolders();
    $("pick-empty").hidden = folders.length > 0;
    $("pick-empty").textContent = EMPTY;
    $("pick-list").replaceChildren(
      ...folders.map((folder) => {
        const item = make("li");
        const add = make("button", "", `Add ${folder.name}`);
        add.onclick = () => void choose(folder.path);
        item.append(add);
        return item;
      }),
    );
    $("pick-all").textContent = "Add the whole music folder";
    $("pick-all").onclick = () => void choose(".");
  } catch (err) {
    pickStatus(describeError(err));
  }
}

/** Draw the guide for what the server says now. */
export async function showGuide(): Promise<void> {
  let step: Step;
  try {
    step = firstRunStep(await getFirstRun(), await isHost());
  } catch (err) {
    $("guide-status").textContent = describeError(err);
    return;
  }
  $("guide-status").textContent = "";
  draw(step);
  if (step === "pick") await showChoices();
}
