// The song entry page (index.html): upload a song package and follow its processing.
import { buildForm, buildManifest, describeStages, pollStatus, uploadSong } from "./ingest.js";

const $ = (id) => document.getElementById(id);

function showStages(status) {
  const ul = $("stages");
  ul.textContent = "";
  for (const stage of describeStages(status)) {
    const li = document.createElement("li");
    li.className = stage.state === "error" ? "failed" : stage.state === "complete" ? "done" : "";
    li.textContent = `${stage.label}: ${stage.mark}`;
    ul.append(li);
  }
  if (status.error) {
    const li = document.createElement("li");
    li.className = "failed";
    li.textContent = status.error;
    ul.append(li);
  }
}

$("song-form").onsubmit = async (event) => {
  event.preventDefault();
  $("error").textContent = "";
  $("submit").disabled = true;
  try {
    const manifest = buildManifest({
      title: $("title").value,
      artist: $("artist").value,
      quality: $("quality").value,
    });
    const form = buildForm({ manifest, audio: $("audio").files[0], lyrics: $("lyrics").files[0] });
    $("progress").hidden = false;
    $("done").hidden = true;
    $("upload-bar").value = 0;
    const queued = await uploadSong(form, { apiKey: $("api-key").value, onProgress: (f) => ($("upload-bar").value = f) });
    $("upload-label").textContent = "Uploaded. Processing...";
    const final = await pollStatus(queued.song_id, { onUpdate: showStages });
    if (final.status === "completed") {
      $("play-link").href = `player.html?id=${encodeURIComponent(queued.song_id)}`;
      $("done").hidden = false;
      $("upload-label").textContent = "Done.";
    } else {
      $("upload-label").textContent = "Processing failed.";
    }
  } catch (e) {
    $("error").textContent = e.message;
  } finally {
    $("submit").disabled = false;
  }
};
