// The song entry page (add.html): upload a song package and follow its processing.
import { describeError } from "./errors.js";
import { byId as $, say } from "./dom.js";
import { hideKeyForHost } from "./host-key.js";
import { buildForm, buildManifest, describeStages, jobProgress, pollStatus, stepLine, uploadSong, type SongStatus } from "./ingest.js";
import { songPage } from "./library.js";

/** What to try when processing fails. */
const NEXT_STEP = "Try another file or the other quality. A host can also try this song again from the player's song list.";

/** When each step was first seen running (ms), for how long it has taken so far. */
let started: Record<string, number> = {};

function showStages(status: SongStatus, quality: string): void {
  $<HTMLProgressElement>("upload-bar").value = jobProgress(status, 1);
  const ul = $("stages");
  ul.textContent = "";
  for (const stage of describeStages(status)) {
    const li = document.createElement("li");
    li.className = stage.state === "error" ? "failed" : stage.state === "complete" ? "done" : "";
    if (stage.state === "processing") started[stage.name] ??= Date.now();
    const since = started[stage.name];
    li.textContent = stepLine(stage, since === undefined ? null : (Date.now() - since) / 1000, quality);
    ul.append(li);
  }
  if (typeof status.error === "string") {
    const li = document.createElement("li");
    li.className = "failed";
    li.textContent = status.error;
    ul.append(li);
  }
}

$("song-form").onsubmit = async (event) => {
  event.preventDefault();
  $("error").textContent = "";
  const submit = $<HTMLButtonElement>("submit");
  submit.disabled = true;
  try {
    const manifest = buildManifest({
      title: $<HTMLInputElement>("title").value,
      artist: $<HTMLInputElement>("artist").value,
      quality: $<HTMLSelectElement>("quality").value,
    });
    const form = buildForm({ manifest, audio: $<HTMLInputElement>("audio").files?.[0], lyrics: $<HTMLInputElement>("lyrics").files?.[0] });
    $("progress").hidden = false;
    $("done").hidden = true;
    say("next-step", null);
    started = {};
    const bar = $<HTMLProgressElement>("upload-bar");
    bar.value = 0;
    const queued = (await uploadSong(form, { apiKey: $<HTMLInputElement>("api-key").value, onProgress: (f) => (bar.value = jobProgress(null, f)) })) as { song_id: string };
    bar.value = jobProgress(null, 1);
    $("upload-label").textContent = "Uploaded. Processing...";
    const quality = manifest.quality ?? "high";
    const final = await pollStatus(queued.song_id, { onUpdate: (status) => showStages(status, quality) });
    if (final.status === "completed") {
      $<HTMLAnchorElement>("play-link").href = songPage("player", queued.song_id);
      $("done").hidden = false;
      $("upload-label").textContent = "Done.";
    } else {
      $("upload-label").textContent = "Processing failed.";
      say("next-step", NEXT_STEP);
    }
  } catch (e) {
    $("error").textContent = describeError(e);
  } finally {
    submit.disabled = false;
  }
};

// A signed-in host uploads on their session: the key field goes, and the browser must not demand it.
void hideKeyForHost($("api-key-box")).then((host) => host && $("api-key").removeAttribute("required"));
