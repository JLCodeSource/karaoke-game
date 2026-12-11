// The Admin page's settings (admin.html). A stored secret never comes back: the page only says whether one is set.
import { byId as $ } from "./dom.js";
import { describeError } from "./errors.js";
import { readSettings, removeAcoustidKey, saveAcoustidKey, type Settings } from "./admin.js";

const STATES = {
  app: "Set.",
  env: "Set in .env (ACOUSTID_KEY). A key saved here is used instead.",
  none: "Not set.",
} as const;

function draw({ acoustid_key }: Settings): void {
  $("acoustid-state").textContent = STATES[acoustid_key.source ?? "none"];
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
$("acoustid-remove").onclick = () => change(removeAcoustidKey);

void showSettings();
