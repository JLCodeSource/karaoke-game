// The music folders, wherever a page shows them: list, add by browsing, rescan with progress, remove.
import { describeError } from "./errors.js";
import { followScan as follow } from "./scan-follow.js";
import { getFirstRun, signInPrompt } from "./first-run.js";
import { isHost } from "./account.js";
import { byId as $, make } from "./dom.js";
import { addFolder, browseFolders, folderLabel, listFolders, removeFolder, startScan, type Browsing, type ScanJob, type MusicFolder } from "./music.js";

/** A signed-in host manages the folders on their session. */
let host = false;
/** What the page does when the folders' files may have changed. */
let changed = (): void => {};
let folderList: MusicFolder[] = [];
let foldersConfigured = false;
/** Whether the session has been asked yet: until then nobody is told they are not a host. */
let hostKnown = false;
let browsing: Browsing | null = null;
const folderStatus = (text: string): void => void ($("folder-status").textContent = text);

/** A folder's button, which says in a tooltip what a press does. */
function tool(text: string, title: string, press: () => Promise<void>): HTMLButtonElement {
  const button = make("button", "", text);
  button.title = title;
  button.onclick = () => void press();
  return button;
}

/** One folder: what it holds in words, and (for a host) buttons to scan it again or forget it. */
function folderRow(folder: MusicFolder): HTMLElement {
  const li = make("li");
  li.append(make("span", "", folderLabel(folder)));
  if (host) {
    const rescan = tool("Rescan", "Look through this folder again for new, changed and removed files", () => beginScan(folder.folder_id));
    const remove = tool("Remove", "Forget this folder and its list of files; your files are not touched", () => forgetFolder(folder));
    li.append(rescan, remove);
  }
  return li;
}

/** Tell a visitor who is not a host why the folder tools are missing, and where to go (the account page, or the guide). */
async function explainSignIn(): Promise<void> {
  const hostExists = await getFirstRun().then((status) => status.host_exists, () => true);
  const prompt = signInPrompt(hostExists);
  $("folder-signin-text").textContent = prompt.text;
  const link = $<HTMLAnchorElement>("folder-signin-link");
  link.textContent = prompt.label;
  link.href = prompt.href;
  $("folder-signin").hidden = false;
}

function drawFolders(): void {
  $("folder-list").replaceChildren(...folderList.map(folderRow));
  $("folder-tools").hidden = !host;
  $("folder-signin").hidden = true;
  if (hostKnown && !host && foldersConfigured) void explainSignIn();
}

async function loadFolders(): Promise<void> {
  try {
    const listing = await listFolders();
    folderList = listing.folders ?? [];
    foldersConfigured = listing.configured;
    drawFolders();
  } catch (err) {
    folderStatus(describeError(err));
  }
}

async function forgetFolder(folder: MusicFolder): Promise<void> {
  try {
    await removeFolder(folder.folder_id);
  } catch (err) {
    folderStatus(describeError(err));
    return;
  }
  folderStatus(`Removed ${folder.label}; your files are not touched.`);
  changed();
  await loadFolders();
}

const followScan = (job: ScanJob): void =>
  follow(job, {
    status: folderStatus,
    done: () => {
      void loadFolders();
      changed();
    },
  });

async function beginScan(folderId?: number): Promise<void> {
  try {
    followScan(await startScan(folderId));
  } catch (err) {
    folderStatus(describeError(err));
  }
}

async function browseTo(path?: string): Promise<void> {
  try {
    browsing = await browseFolders(path);
  } catch (err) {
    folderStatus(describeError(err));
    return;
  }
  const here = browsing;
  $("browse-path").textContent = here.path;
  $("browse-up").hidden = here.parent === null;
  $("browse-list").replaceChildren(
    ...here.folders.map((sub) => {
      const li = make("li");
      const open = make("button", "", sub.name);
      open.onclick = () => void browseTo(sub.path);
      li.append(open);
      return li;
    }),
  );
}

async function addBrowsed(): Promise<void> {
  if (!browsing) return;
  try {
    const added = await addFolder(browsing.path);
    $("browser").hidden = true;
    folderStatus(`Added ${added.label}.`);
    await beginScan(added.folder_id);
  } catch (err) {
    folderStatus(describeError(err));
  }
}

/** Go up one folder; the music root is browsed with no path. */
function browseUp(): void {
  const parent = browsing?.parent;
  if (parent === null || parent === undefined) return;
  void browseTo(parent === "." ? undefined : parent);
}

/** Run the page's folder tools; `onChange` is called when the folders' files may have changed. */
export function showFolders(onChange: () => void): void {
  changed = onChange;
  $("browser").hidden = true;
  $("add-folder").onclick = () => {
    $("browser").hidden = false;
    void browseTo();
  };
  $("browse-up").onclick = browseUp;
  $("browse-add").onclick = () => void addBrowsed();
  $("browse-close").onclick = () => void ($("browser").hidden = true);
  $("rescan-all").onclick = () => void beginScan();
  void loadFolders();
  void isHost().then((yes) => {
    host = yes;
    hostKnown = true;
    drawFolders();
  });
}
