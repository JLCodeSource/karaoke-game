import { fetchSong, normalizeSong } from "./api.js";
import { describeSaved, saveResult, songBoard } from "./performances.js";
import { whoAmI } from "./account.js";
import { listSongs } from "./ingest.js";
import { SORTS, applyLibrary, debounce, describeSong, libraryParams } from "./library.js";
import { QueueUnavailable, createQueueClient, describeTurn, nextWaiting, parseSingers, turnUrl } from "./queue.js";

const queue = createQueueClient();

import { mockRaw, synthWavBlobUrl, createFakeSinger } from "./mock.js";
import { drawRoll, pitchRange } from "./roll.js";
import { createLyricsView } from "./lyrics-view.js";
import { createTransport } from "./transport.js";
import { createScorer, midiName } from "./score.js";
import { startMic, playClicks } from "./mic.js";
import { detectOnsets, estimateLatency, loadLatency, saveLatency } from "./calibration.js";
import { STEP, clampOffset, formatOffset, loadNudge, lyricTime, saveNudge } from "./offset.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const useMock = params.has("mock");
const fakeMic = params.has("fakemic");
const debugPitch = params.has("debug"); // ?debug shows the raw pitch readings, for tuning the voicing gate

async function load() {
  if (useMock) {
    const raw = mockRaw();
    raw.audioBlobUrl = synthWavBlobUrl(raw.melody_notes);
    return normalizeSong(raw);
  }
  const id = params.get("id") ?? $("song-id").value.trim();
  if (!id) throw new Error("Choose a song below, or open with ?mock=1.");
  return fetchSong(id);
}

function setup(song) {
  const audio = $("audio");
  const canvas = $("roll");
  const ctx = canvas.getContext("2d");
  const range = pitchRange(song.notes);
  const view = createLyricsView($("lyrics"), song.lines, { timed: song.lyricsTimed });
  const scorer = createScorer(song.notes, { latency: loadLatency() });
  let nudge = loadNudge(song.id); // this browser's adjustment, on top of the song's own lyric offset
  const showOffset = () => ($("lyrics-offset").textContent = formatOffset(clampOffset(song.lyricOffset + nudge)));
  showOffset();
  let micLatency = 0; // the capture window's own delay, known once the microphone is open
  let mic = null;
  let singerMidi = null;
  $("lyrics-note").hidden = song.lyricsTimed;
  const singer = params.get("singer");
  const songTitle = song.artist ? `${song.title} - ${song.artist}` : song.title;
  $("title").textContent = singer ? `${singer} singing ${songTitle}` : songTitle;
  audio.src = song.audioUrl;

  const size = () => {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { width: w, height: h };
  };
  let dims = size();
  const render = (t) => {
    drawRoll(ctx, song.notes, t, { ...dims, range, grades: mic ? scorer.grades(t) : undefined, singer: mic ? { midi: singerMidi } : undefined });
    view.update(lyricTime(t, song.lyricOffset + nudge));
    $("time").textContent = `${t.toFixed(1)}s`;
    canvas.dataset.time = t.toFixed(2);
    if (mic) {
      $("score").textContent = String(scorer.summary(t).score);
      $("score").dataset.value = $("score").textContent;
    }
  };
  window.addEventListener("resize", () => { dims = size(); render(audio.currentTime); });
  const transport = createTransport(audio, render);

  let levelSink = null; // set while calibrating: receives every frame's level
  const onFrame = (frame) => {
    const { midi } = frame;
    levelSink?.(frame);
    singerMidi = midi;
    if (debugPitch) {
      const { hz = null, clarity = 0, rms = 0 } = frame;
      $("pitch-debug").hidden = false;
      $("pitch-debug").textContent = `${hz === null ? "-" : hz.toFixed(1)} Hz  clarity ${clarity.toFixed(2)}  level ${rms.toFixed(3)}`;
    }
    $("pitch").textContent = midi === null ? "-" : midiName(midi);
    if (!audio.paused) scorer.addSample(audio.currentTime - micLatency, midi);
  };
  const applyLatency = (seconds) => { scorer.options.latency = seconds; $("latency").textContent = `${Math.round(seconds * 1000)} ms`; };
  applyLatency(scorer.options.latency);

  async function enableMic() {
    $("mic").disabled = true;
    try {
      if (fakeMic) {
        mic = createFakeSinger(song.notes, () => audio.currentTime, onFrame);
      } else {
        mic = await startMic(onFrame);
        micLatency = mic.windowDelay;
      }
      $("mic").textContent = "Microphone on";
      $("calibrate").disabled = fakeMic;
      $("score-box").hidden = false;
      render(audio.currentTime);
    } catch (e) {
      $("status").textContent = `Microphone unavailable: ${e.message}`;
      $("mic").disabled = false;
    }
  }
  $("mic").onclick = enableMic;

  $("calibrate").onclick = async () => {
    if (!mic || fakeMic) return;
    $("calibrate").disabled = true;
    $("status").textContent = 'Tap, clap or say "ta" on each click...';
    const frames = [];
    levelSink = ({ rms }) => frames.push({ t: performance.now() / 1000, rms });
    const clicks = await playClicks();
    await new Promise((resolve) => setTimeout(resolve, (clicks.at(-1) - performance.now() / 1000 + 1) * 1000));
    levelSink = null;
    const latency = estimateLatency(clicks, detectOnsets(frames));
    if (latency === null) {
      $("status").textContent = "Could not hear enough taps - try again a little louder.";
    } else {
      const seconds = Math.max(0, latency);
      applyLatency(seconds);
      saveLatency(seconds);
      $("status").textContent = `Latency set to ${Math.round(seconds * 1000)} ms.`;
    }
    $("calibrate").disabled = false;
  };

  const showResults = () => {
    if (!mic) return;
    const r = scorer.summary();
    $("final-score").textContent = String(r.score);
    $("result-detail").textContent = `${r.counts.perfect} perfect, ${r.counts.good} good, ${r.counts.ok} ok, ${r.counts.miss} missed - longest streak ${r.bestStreak}`;
    $("results").hidden = false;
    if (signedIn && !useMock && r.notesDone > 0) saveAndShowBoard(song.id, r); // nothing sung: nothing to keep
  };
  const restart = () => { scorer.reset(); $("results").hidden = true; transport.seek(0); };

  $("play").onclick = () => (audio.paused ? audio.play() : audio.pause());
  audio.addEventListener("play", () => ($("play").textContent = "Pause"));
  audio.addEventListener("pause", () => ($("play").textContent = "Play"));
  audio.addEventListener("ended", showResults);
  audio.addEventListener("ended", async () => {
    if (useMock) return;
    const turn = await queue.list().then(({ turns }) => nextWaiting(turns), () => null);
    if (!turn) return;
    $("next-up-text").textContent = describeTurn(turn);
    $("next-up-go").onclick = startNextTurn;
    $("next-up").hidden = false;
  });
  $("restart").onclick = restart;
  const shiftLyrics = (delta) => {
    nudge = clampOffset(nudge + delta);
    saveNudge(song.id, nudge);
    showOffset();
    render(audio.currentTime);
  };
  $("lyrics-earlier").onclick = () => shiftLyrics(-STEP);
  $("lyrics-later").onclick = () => shiftLyrics(STEP);
  $("again").onclick = () => { restart(); audio.play(); };
  render(0);
  if (fakeMic) enableMic();
}

/** Finish the current turn on the server, start the next and open it. */
async function startNextTurn() {
  try {
    const turn = await queue.next();
    if (turn) location.href = turnUrl(turn);
    else $("status").textContent = "Nobody is waiting in the queue.";
  } catch (err) {
    $("status").textContent = err.message;
  }
}

let queueBusy = null; // the last refresh, so bursts of events do not overlap
async function renderQueue() {
  const box = $("queue-box");
  let turns;
  try {
    ({ turns } = await queue.list());
  } catch (err) {
    box.hidden = false;
    $("queue-list").textContent = "";
    $("queue-error").textContent = err instanceof QueueUnavailable ? "The shared queue needs the catalog database." : err.message;
    $("queue-error").hidden = false;
    $("queue-start").disabled = true;
    return;
  }
  $("queue-error").hidden = true;
  const list = $("queue-list");
  list.textContent = "";
  for (const turn of turns) {
    const li = document.createElement("li");
    li.textContent = describeTurn(turn);
    if (turn.status === "singing") {
      li.className = "singing";
      li.prepend("Now: ");
    } else {
      const controls = [
        ["\u2191", "Earlier", () => queue.move(turn.entry_id, -1)],
        ["\u2193", "Later", () => queue.move(turn.entry_id, 1)],
        ["\u2715", "Remove", () => queue.remove(turn.entry_id)],
      ];
      for (const [text, label, change] of controls) {
        const button = document.createElement("button");
        button.textContent = text;
        button.setAttribute("aria-label", `${label}: ${describeTurn(turn)}`);
        button.onclick = () => change().catch((err) => ($("status").textContent = err.message)); // the event redraws
        li.append(button);
      }
    }
    list.append(li);
  }
  const waiting = nextWaiting(turns);
  $("queue-start").disabled = !waiting;
  $("queue-start").textContent = turns.some((t) => t.status === "singing") ? "Next turn" : "Start the first turn";
  $("queue-start").onclick = startNextTurn;
  box.hidden = false;
}
const refreshQueue = () => (queueBusy = (queueBusy ?? Promise.resolve()).then(renderQueue, renderQueue));

function renderSongList(songs) {
  const ul = $("song-list");
  ul.textContent = "";
  for (const song of songs) {
    const { label, playable, badges } = describeSong(song);
    const li = document.createElement("li");
    if (playable) {
      const a = document.createElement("a");
      a.href = `?id=${encodeURIComponent(song.song_id)}`;
      a.textContent = label;
      const add = document.createElement("button");
      add.textContent = "Queue";
      add.title = "Add a turn for the singers named above (nobody named: open to anyone)";
      add.onclick = () =>
        queue
          .add(song.song_id, parseSingers($("queue-singer").value), { fair: $("queue-fair").checked })
          .catch((err) => ($("status").textContent = err.message)); // the queue event redraws the list
      li.append(a, add);
    } else {
      li.className = "unplayable";
      li.textContent = label;
    }
    for (const text of badges) {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = text;
      li.append(badge);
    }
    ul.append(li);
  }
  $("song-empty").hidden = songs.length > 0;
  $("song-count").textContent = songs.length ? `(${songs.length})` : "";
}

async function showSongList() {
  refreshQueue();
  queue.subscribe(refreshQueue); // every screen sees every change
  const sort = $("song-sort");
  if (!sort.options.length) {
    for (const [value, text] of Object.entries(SORTS)) sort.append(new Option(text, value));
  }
  const refresh = async () => {
    const choice = { q: $("song-search").value, sort: sort.value };
    try {
      const songs = applyLibrary(await listSongs({ params: libraryParams(choice) }), choice);
      renderSongList(songs);
      $("song-list-box").hidden = false;
    } catch {
      /* no backend or no songs yet: the id box still works */
    }
  };
  $("song-search").oninput = debounce(refresh, 250);
  sort.onchange = refresh;
  await refresh();
}

let signedIn = null; // the player, once known: their results are saved on the server

/** Who is signed in, in the corner. Accounts are optional: without a backend (mock mode) nothing is asked. */
async function showAccount() {
  if (useMock) {
    $("account").hidden = true;
    return;
  }
  const me = await whoAmI();
  signedIn = me;
  if (!me) return;
  $("account-link").textContent = me.name;
  $("account-link").title = "Signed in: sign out or switch";
}

async function init() {
  showAccount();
  $("status").textContent = useMock ? "Mock data mode (no backend)" : "";
  $("song-form").hidden = useMock;
  const go = async () => {
    try {
      $("status").textContent = "Loading...";
      const song = await load();
      $("player").hidden = false; // must be visible before the canvas is sized
      setup(song);
      $("status").textContent = useMock ? "Mock data mode (no backend)" : "";
    } catch (e) {
      $("status").textContent = e.message;
    }
  };
  $("song-form").onsubmit = (e) => { e.preventDefault(); go(); };
  if (useMock || params.get("id")) go();
  else showSongList();
}
init();

/** Save a signed-in player's result and show the song's board, with them marked. */
async function saveAndShowBoard(songId, summary) {
  try {
    const saved = await saveResult(songId, summary.score, { counts: summary.counts, best_streak: summary.bestStreak });
    $("saved").textContent = describeSaved(saved);
    const entries = await songBoard(songId);
    $("board").replaceChildren(
      ...entries.map((e) => {
        const li = document.createElement("li");
        li.textContent = `${e.name}  ${e.score}`;
        if (e.player_id === signedIn.player_id) li.className = "me";
        return li;
      }),
    );
    $("board-box").hidden = entries.length === 0;
  } catch (err) {
    $("saved").textContent = err.message;
  }
}
