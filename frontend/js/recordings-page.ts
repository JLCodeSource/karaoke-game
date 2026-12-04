// The recordings page (recordings.html): a signed-in player's audio takes and videos, each with a player.
// Everything from the server goes in as text (textContent, src), never as markup.
import { byId as $, makeButton } from "./dom.js";
import { whoAmI } from "./account.js";
import { describeError } from "./errors.js";
import { deleteRecording, myRecordings, recordingUrl, type Recording, type RecordingKind } from "./recordings.js";

const KIND_NAMES = { audio: "Audio take", video: "Video" } as const;

/** "Video of night-tune": what the row is, also how its buttons are spoken. */
const describe = (recording: Recording): string => `${KIND_NAMES[recording.kind]} of ${recording.song_id}`;

/** A button that a style rule or test can find by class. */
function classed(className: string, el: HTMLButtonElement): HTMLButtonElement {
  el.className = className;
  return el;
}

function row(recording: Recording): HTMLLIElement {
  const li = document.createElement("li");
  const what = document.createElement("p");
  what.className = "what";
  const when = document.createElement("span");
  when.className = "when";
  when.textContent = ` · ${new Date(recording.created_at * 1000).toLocaleString()}`;
  what.append(describe(recording), when);
  const media = document.createElement(recording.kind === "video" ? "video" : "audio");
  media.setAttribute("controls", "");
  media.setAttribute("preload", "metadata");
  media.src = recordingUrl(recording.recording_id);
  li.append(what, media, ...deleteButtons(recording, li));
  return li;
}

/** Delete, which asks first: "Delete for good" sends it, "Keep" changes nothing. */
function deleteButtons(recording: Recording, li: HTMLLIElement): HTMLButtonElement[] {
  const asking = (on: boolean): void => {
    start.hidden = on;
    confirm.hidden = !on;
    keep.hidden = !on;
  };
  const name = describe(recording);
  const start = classed("delete", makeButton("Delete", `Delete the ${name}`, () => asking(true)));
  const keep = classed("keep", makeButton("Keep", `Keep the ${name}`, () => asking(false)));
  const confirm = classed("confirm-delete danger", makeButton("Delete for good", `Delete the ${name} for good`, async () => {
    try {
      await deleteRecording(recording.recording_id);
      li.remove();
      $("message").textContent = "Deleted.";
      $("empty").hidden = $("recording-list").children.length > 0;
    } catch (err: unknown) {
      asking(false);
      $("message").textContent = describeError(err);
    }
  }));
  asking(false);
  return [start, confirm, keep];
}

async function show(): Promise<void> {
  const me = await whoAmI();
  $("signed-out").hidden = Boolean(me);
  $("signed-in").hidden = !me;
  if (!me) return;
  $("me").textContent = me.name;
  await showList();
}

/** The chosen kind: "" (everything), "audio" or "video". */
const chosenKind = (): RecordingKind | undefined => {
  const value = $<HTMLSelectElement>("kind").value;
  return value === "audio" || value === "video" ? value : undefined;
};

async function showList(): Promise<void> {
  const kind = chosenKind();
  const recordings = await myRecordings(undefined, kind ? { kind } : {});
  $("recording-list").replaceChildren(...recordings.map(row));
  $("empty").hidden = recordings.length > 0;
}

$("kind").onchange = () => showList();

void show();
