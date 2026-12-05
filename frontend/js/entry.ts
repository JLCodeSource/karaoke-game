// The song entry page (add.html): upload a song package and follow its processing.
import { byId as $ } from "./dom.js";
import { hideKeyForHost } from "./host-key.js";
import { buildForm, buildManifest, describeStages, pollStatus, uploadSong, type SongStatus } from "./ingest.js";
import { songPage } from "./library.js";

function showStages(status: SongStatus): void {
  const ul = $("stages");
  ul.textContent = "";
  for (const stage of describeStages(status)) {
    const li = document.createElement("li");
    li.className = stage.state === "error" ? "failed" : stage.state === "complete" ? "done" : "";
    li.textContent = `${stage.label}: ${stage.mark}`;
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
    const bar = $<HTMLProgressElement>("upload-bar");
    bar.value = 0;
    const queued = (await uploadSong(form, { apiKey: $<HTMLInputElement>("api-key").value, onProgress: (f) => (bar.value = f) })) as { song_id: string };
    $("upload-label").textContent = "Uploaded. Processing...";
    const final = await pollStatus(queued.song_id, { onUpdate: showStages });
    if (final.status === "completed") {
      $<HTMLAnchorElement>("play-link").href = songPage("player", queued.song_id);
      $("done").hidden = false;
      $("upload-label").textContent = "Done.";
    } else {
      $("upload-label").textContent = "Processing failed.";
    }
  } catch (e) {
    $("error").textContent = e instanceof Error ? e.message : String(e);
  } finally {
    submit.disabled = false;
  }
};

// A signed-in host uploads on their session: the key field goes, and the browser must not demand it.
void hideKeyForHost($("api-key-box")).then((host) => host && $("api-key").removeAttribute("required"));
