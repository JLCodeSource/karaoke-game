// The listening lab page: pick a song and an excerpt, play the separation options blind as letters, rate what you hear.
import { byId as $ } from "./dom.js";
import { describeError } from "./errors.js";
import { DEFAULT_EXCERPT, blindCandidates, oneOptionNote, clampExcerpt, describeExcerpt, loopExcerpt, ratingBody, saveRating, songLength, stemUrl, type Candidate, type Excerpt, type LabSong, type Stem } from "./lab.js";
import { describeSong, songPage, type SongSummary } from "./library.js";
import { describeOption, fetchStemOptions, switchStems } from "./stem-options.js";

const songSelect = $<HTMLSelectElement>("song");
const startInput = $<HTMLInputElement>("start");
const durationInput = $<HTMLInputElement>("duration");
const stemSelect = $<HTMLSelectElement>("stem");
const scoreSelect = $<HTMLSelectElement>("score");
const status = $("status");
const audio = $<HTMLAudioElement>("audio");
const rate = $("rate");

const summaries = new Map<string, SongSummary>();
let song: LabSong | null = null;
let candidates: Candidate[] = [];
let buttons: HTMLButtonElement[] = [];
let excerpt: Excerpt = DEFAULT_EXCERPT;
let current: Candidate | null = null;
let started = false;
let stopLoop: (() => void) | null = null;

const say = (text: string): void => {
  status.textContent = text;
};

function readExcerpt(): Excerpt {
  return clampExcerpt(Number(startInput.value), Number(durationInput.value), songLength(audio));
}

function showExcerpt(): void {
  if (!song) return;
  excerpt = readExcerpt();
  $("excerpt").textContent = describeExcerpt(song, excerpt);
}

/** Loop playback inside the current excerpt, replacing any earlier loop; `false` just stops looping. */
function loopCurrentExcerpt(on: boolean): void {
  stopLoop?.();
  stopLoop = on ? loopExcerpt(audio, excerpt) : null;
}

/** Stop listening: the next letter pressed starts from the excerpt's start. */
function reset(): void {
  loopCurrentExcerpt(false);
  audio.pause();
  started = false;
  current = null;
  rate.hidden = true;
  showExcerpt();
}

function play(listening: LabSong, candidate: Candidate): void {
  const stem = stemSelect.value as Stem;
  const url = stemUrl(listening.id, candidate.option, stem);
  if (started) {
    // the same position in the other option's stem
    switchStems({ music: audio, guide: null }, { music: url, guide: "" });
  } else {
    started = true;
    const begin = (): void => {
      audio.removeEventListener("loadedmetadata", begin);
      showExcerpt(); // now the real length is known, the excerpt is cut to fit it
      loopCurrentExcerpt(true);
      audio.currentTime = excerpt.start;
      audio.play().catch(() => {});
    };
    audio.addEventListener("loadedmetadata", begin);
    audio.src = url;
  }
  current = candidate;
  rate.hidden = false;
  say("");
}

/** Each separation option's state for the song, or null when the server cannot say. */
async function optionStates(songId: string): Promise<Record<string, string> | null> {
  try {
    const res = await fetch(`/songs/${encodeURIComponent(songId)}/status`);
    return res.ok ? (((await res.json()) as { options?: Record<string, string> }).options ?? null) : null;
  } catch {
    return null;
  }
}

async function chooseSong(): Promise<void> {
  const summary = summaries.get(songSelect.value);
  candidates = [];
  buttons = [];
  $("choices").replaceChildren();
  const chosen: LabSong | null = summary ? { id: summary.song_id, artist: summary.artist || "Unknown artist", title: summary.title } : null;
  song = chosen;
  audio.removeAttribute("src"); // the last song's length is not this one's
  audio.load();
  $("song-links").hidden = !chosen;
  if (!chosen) return reset();
  $<HTMLAnchorElement>("sing-link").href = songPage("player", chosen.id);
  $<HTMLAnchorElement>("notes-link").href = songPage("melody", chosen.id);
  const stems = await fetchStemOptions(chosen.id);
  if (!stems || stems.options.length < 2) {
    song = null;
    reset();
    return say(oneOptionNote(stems?.options ?? [], await optionStates(chosen.id)));
  }
  candidates = blindCandidates(stems.options);
  buttons = candidates.map((candidate) => {
    const button = document.createElement("button");
    button.textContent = candidate.label;
    button.onclick = () => play(chosen, candidate);
    return button;
  });
  $("choices").append(...buttons);
  reset();
  say("Press a letter to listen, press another to switch at the same spot.");
}

async function save(): Promise<void> {
  if (!song || !current) return say("Play one of the letters first");
  const heard = current;
  const result = await saveRating(ratingBody(song, excerpt, heard.option, stemSelect.value as Stem, Number(scoreSelect.value)));
  if (!result.ok) return say(result.message);
  say("Saved");
  const button = buttons[candidates.indexOf(heard)];
  if (button) button.textContent = `${heard.label} · ${describeOption(heard.option)}`;
}

async function load(): Promise<void> {
  try {
    const res = await fetch("/api/v1/songs?sort=title");
    if (!res.ok) throw new Error(`the library answered ${res.status}`);
    const ready = ((await res.json()) as SongSummary[]).filter((s) => describeSong(s).playable);
    const options = [new Option("Choose a song", "")];
    for (const s of ready) {
      summaries.set(s.song_id, s);
      options.push(new Option(describeSong(s).label, s.song_id));
    }
    songSelect.replaceChildren(...options);
  } catch (error) {
    say(`Could not load the library: ${describeError(error)}`);
  }
}

// the defaults live in lab.ts only, so the page and the clamp cannot disagree
startInput.value = String(DEFAULT_EXCERPT.start);
durationInput.value = String(DEFAULT_EXCERPT.duration);
songSelect.onchange = chooseSong;
for (const input of [startInput, durationInput, stemSelect]) input.onchange = reset;
$("save").onclick = save;
await load();
// opened for one song (the player and the notes page link here with ?id=): choose it at once
const linked = new URLSearchParams(globalThis.location?.search ?? "").get("id");
if (linked && summaries.has(linked)) {
  songSelect.value = linked;
  await chooseSong();
}
