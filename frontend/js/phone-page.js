// The phone's page (phone.html): one tap to start the microphone (and camera), then it stays connected to the player.
import { joinAsPhone, parseJoinHash } from "./phone.js";

const $ = (id) => document.getElementById(id);
const MESSAGES = {
  waiting: "Connecting to the player...",
  connected: "Connected: your voice is going to the player. Keep this page open.",
  left: "The player left. Reconnecting when it is back.",
  closed: "Disconnected from the game.",
  refused: "This link has expired. Scan the QR code on the player again.",
};

const join = parseJoinHash(location.hash);
if (!join) {
  $("status").textContent = "This link is missing its code. Scan the QR code on the player.";
} else if (!navigator.mediaDevices?.getUserMedia) {
  $("status").textContent = "This page needs HTTPS to use the microphone (see docs/https.md).";
} else {
  $("start-box").hidden = false;
  let link = null;
  const start = async (video) => {
    $("start-box").hidden = true;
    try {
      link = await joinAsPhone({ ...join, video, onState: (state) => ($("status").textContent = MESSAGES[state]) });
    } catch (e) {
      $("status").textContent = `Could not use the microphone: ${e.message}`;
      $("start-box").hidden = false;
      return;
    }
    $("stop").hidden = false;
    if (video) {
      $("preview").srcObject = link.stream;
      $("preview").hidden = false;
      $("preview").play();
    }
    meter(link.stream);
  };
  $("start-mic").onclick = () => start(false);
  $("start-cam").onclick = () => start(true);
  $("stop").onclick = () => {
    link?.stop();
    $("stop").hidden = true;
    $("level").hidden = true;
    $("status").textContent = "Stopped.";
    $("start-box").hidden = false;
  };
}

/** A small level bar, so the singer sees the phone hears them. */
function meter(stream) {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  $("level").hidden = false;
  const tick = () => {
    analyser.getFloatTimeDomainData(samples);
    const rms = Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length);
    $("level").firstElementChild.style.width = `${Math.min(100, rms * 400)}%`;
    if (!$("level").hidden) requestAnimationFrame(tick);
    else context.close();
  };
  tick();
}
