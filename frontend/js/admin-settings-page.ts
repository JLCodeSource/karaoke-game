// The Admin page's settings (admin.html). A stored secret never comes back: the page only says whether one is set.
import { byId as $ } from "./dom.js";
import { describeError } from "./errors.js";
import { allowRenaming, readSettings, removeAcoustidKey, saveAcoustidKey, type Settings } from "./admin.js";

const KEY_STATES = {
  app: "Set.",
  env: "Set in .env (ACOUSTID_KEY). A key saved here is used instead.",
  none: "Not set.",
} as const;

const RENAMING_STATES = {
  off: "Renaming is off: no file is renamed.",
  on: "Renaming is on: a host may rename a file from the library. Undo is offered for each rename.",
  readOnly: "The music folder is mounted read-only (MUSIC_READ_ONLY=true in .env), so no file can be renamed. Remove that setting and restart to allow it.",
} as const;

const renamingState = ({ allowed, read_only }: Settings["renaming"]): keyof typeof RENAMING_STATES =>
  read_only ? "readOnly" : allowed ? "on" : "off";

function drawRenaming(renaming: Settings["renaming"]): void {
  const box = $<HTMLInputElement>("renaming-allowed");
  box.checked = renaming.allowed;
  box.disabled = renaming.read_only;
  $("renaming-state").textContent = RENAMING_STATES[renamingState(renaming)];
}

function draw({ acoustid_key, renaming }: Settings): void {
  drawRenaming(renaming);
  $("acoustid-state").textContent = KEY_STATES[acoustid_key.source ?? "none"];
  $("acoustid-save").textContent = acoustid_key.set ? "Replace key" : "Save key";
  $("acoustid-remove").hidden = acoustid_key.source !== "app";
}

/** Draw the settings; they stay hidden from anyone the server will not show them to. */
export async function showSettings(): Promise<void> {
  const settings = await readSettings().catch(() => null);
  $("settings").hidden = settings === null;
  if (settings) draw(settings);
}

async function change(send: () => Promise<unknown>): Promise<void> {
  $("settings-message").textContent = "";
  try {
    await send();
    await showSettings();
  } catch (err: unknown) {
    $("settings-message").textContent = describeError(err);
  }
}

$("acoustid-save").onclick = () => {
  const box = $<HTMLInputElement>("acoustid-key");
  const key = box.value.trim();
  if (!key) {
    $("settings-message").textContent = "Enter the key first.";
    return;
  }
  return change(async () => {
    await saveAcoustidKey(key);
    box.value = "";
  });
};
$("renaming-allowed").onchange = () => change(() => allowRenaming($<HTMLInputElement>("renaming-allowed").checked));
$("acoustid-remove").onclick = () => change(removeAcoustidKey);

void showSettings();
