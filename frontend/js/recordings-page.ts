// The recordings page (recordings.html): a signed-in player's audio takes and videos, each with a player.
// Everything from the server goes in as text (textContent, src), never as markup.
import { byId as $ } from "./dom.js";
import { whoAmI } from "./account.js";
import { myRecordings, recordingUrl, type Recording } from "./recordings.js";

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
  li.append(what, media);
  return li;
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
