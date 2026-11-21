import { fetchSong, normalizeSong } from "./api.js";
import { listSongs } from "./ingest.js";
import { SORTS, applyLibrary, debounce, describeSong, libraryParams } from "./library.js";
import { enqueue, loadQueue, move, removeAt, saveQueue, takeNext, turnUrl } from "./queue.js";
import { mockRaw, synthWavBlobUrl, createFakeSinger } from "./mock.js";
import { drawRoll, pitchRange } from "./roll.js";
import { createLyricsView } from "./lyrics-view.js";
import { createTransport } from "./transport.js";
import { createScorer, midiName } from "./score.js";
import { startMic, playClicks } from "./mic.js";
import { detectOnsets, estimateLatency, loadLatency, saveLatency } from "./calibration.js";
import { followClock, loadGuideVolume, saveGuideVolume } from "./guide.js";
import { SHOW, loadSingerName, recordScore, saveSingerName } from "./scores.js";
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
  if (song.vocalUrl) {
    const guideAudio = $("guide-audio");
    guideAudio.src = song.vocalUrl;
    const follower = followClock(audio, guideAudio, loadGuideVolume());
    const slider = $("guide");
    slider.value = String(loadGuideVolume());
    slider.oninput = () => {
      follower.setVolume(Number(slider.value));
      saveGuideVolume(Number(slider.value));
    };
    $("guide-box").hidden = false;
  }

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

  $("singer").value = params.get("singer") ?? loadSingerName(); // a queue turn says who is singing
  $("singer").onchange = () => saveSingerName($("singer").value);
  const showBoard = (board, mine = null) => {
    const list = $("leaderboard");
    list.textContent = "";
    for (const entry of board.slice(0, SHOW)) {
      const li = document.createElement("li");
      li.textContent = `${entry.name}  ${entry.score}`;
      if (entry === mine) li.className = "mine";
      list.append(li);
    }
  };
  const showResults = () => {
    if (!mic) return;
    const r = scorer.summary();
    const recorded = recordScore(song.id, { name: $("singer").value, score: r.score });
    showBoard(recorded.board, recorded.rank ? recorded.board[recorded.rank - 1] : null);
    $("result-badge").textContent = recorded.best && recorded.board.length > 1
      ? "New best for this song!"
      : recorded.personalBest ? "Your best yet!" : "";
    $("final-score").textContent = String(r.score);
    $("result-detail").textContent = `${r.counts.perfect} perfect, ${r.counts.good} good, ${r.counts.ok} ok, ${r.counts.miss} missed - longest streak ${r.bestStreak}`;
    $("results").hidden = false;
  };
  const restart = () => { scorer.reset(); $("results").hidden = true; transport.seek(0); };

  $("play").onclick = () => (audio.paused ? audio.play() : audio.pause());
  audio.addEventListener("play", () => ($("play").textContent = "Pause"));
  audio.addEventListener("pause", () => ($("play").textContent = "Play"));
  audio.addEventListener("ended", showResults);
  audio.addEventListener("ended", () => {
    const [turn] = takeNext(loadQueue());
    if (!turn) return;
    $("next-up-text").textContent = `${turn.singer} - ${turn.title}`;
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

function startNextTurn() {
  const [turn, rest] = takeNext(loadQueue());
  if (!turn) return;
  saveQueue(rest);
  location.href = turnUrl(turn);
}

function renderQueue() {
  const queue = loadQueue();
  const list = $("queue-list");
  list.textContent = "";
  queue.forEach((turn, index) => {
    const li = document.createElement("li");
    li.textContent = `${turn.singer} - ${turn.title}`;
    const controls = [
      ["\u2191", "Earlier", () => move(queue, index, -1)],
      ["\u2193", "Later", () => move(queue, index, 1)],
      ["\u2715", "Remove", () => removeAt(queue, index)],
    ];
    for (const [text, label, change] of controls) {
      const button = document.createElement("button");
      button.textContent = text;
      button.setAttribute("aria-label", `${label}: ${turn.singer}`);
      button.onclick = () => {
        saveQueue(change());
        renderQueue();
      };
      li.append(button);
    }
    list.append(li);
  });
  $("queue-start").disabled = queue.length === 0;
  $("queue-start").onclick = startNextTurn;
  $("queue-box").hidden = false;
}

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
      add.title = "Add a turn for the singer named above";
      add.onclick = () => {
        saveQueue(enqueue(loadQueue(), { singer: $("queue-singer").value, songId: song.song_id, title: label }));
        renderQueue();
      };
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
  renderQueue();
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

async function init() {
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
