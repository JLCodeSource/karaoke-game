// The recordings page (recordings.html): a signed-in player's audio takes and videos, each with a player.
// Everything from the server goes in as text (textContent, src), never as markup.
import { byId as $ } from "./dom.js";
import { whoAmI } from "./account.js";
import { describeError } from "./errors.js";
import { deleteRecording, myRecordings, recordingUrl, type Recording } from "./recordings.js";

const KIND_NAMES = { audio: "Audio take", video: "Video" } as const;

function row(recording: Recording): HTMLLIElement {
  const li = document.createElement("li");
  const what = document.createElement("p");
  what.className = "what";
  const when = document.createElement("span");
  when.className = "when";
  when.textContent = ` · ${new Date(recording.created_at * 1000).toLocaleString()}`;
  what.append(`${KIND_NAMES[recording.kind]} of ${recording.song_id}`, when);
  const media = document.createElement(recording.kind === "video" ? "video" : "audio");
  media.setAttribute("controls", "");
  media.setAttribute("preload", "metadata");
  media.src = recordingUrl(recording.recording_id);
  li.append(what, media, ...deleteButtons(recording, li));
  return li;
}

function button(text: string, className: string, onclick: () => unknown): HTMLButtonElement {
  const el = document.createElement("button");
  el.textContent = text;
  el.className = className;
  el.onclick = onclick;
  return el;
}

/** Delete, which asks first: "Delete for good" sends it, "Keep" changes nothing. */
function deleteButtons(recording: Recording, li: HTMLLIElement): HTMLButtonElement[] {
  const asking = (on: boolean): void => {
    start.hidden = on;
    confirm.hidden = !on;
    keep.hidden = !on;
  };
  const start = button("Delete", "delete", () => asking(true));
  const keep = button("Keep", "keep", () => asking(false));
  const confirm = button("Delete for good", "confirm-delete danger", async () => {
    try {
      await deleteRecording(recording.recording_id);
      li.remove();
      $("message").textContent = "Deleted.";
      $("empty").hidden = $("recording-list").children.length > 0;
    } catch (err: unknown) {
      asking(false);
      $("message").textContent = describeError(err);
    }
  });
  asking(false);
  return [start, confirm, keep];
}

async function show(): Promise<void> {
  const me = await whoAmI();
  $("signed-out").hidden = Boolean(me);
  $("signed-in").hidden = !me;
  if (!me) return;
  $("me").textContent = me.name;
  const recordings = await myRecordings(undefined);
  $("recording-list").replaceChildren(...recordings.map(row));
  $("empty").hidden = recordings.length > 0;
}

void show();
