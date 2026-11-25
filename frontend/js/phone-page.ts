// The phone's page (phone.html): one tap to start the microphone (and camera), then it stays connected to the player.
import { byId as $ } from "./dom.js";
import { createWakeLock } from "./wake-lock.js";
import { joinAsPhone, parseJoinHash, type PhoneSession, type PhoneState } from "./phone.js";

const MESSAGES: Record<PhoneState, string> = {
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
  let link: PhoneSession | null = null;
  const wake = createWakeLock((text) => {
    $("wake-note").textContent = text ?? "";
    $("wake-note").hidden = text === null;
  }, $<HTMLVideoElement>("wake-video"));
  const start = async (video: boolean): Promise<void> => {
    $("start-box").hidden = true;
    try {
      link = await joinAsPhone({ ...join, video, onState: (state) => ($("status").textContent = MESSAGES[state]) });
    } catch (e) {
      $("status").textContent = `Could not use the microphone: ${e instanceof Error ? e.message : String(e)}`;
      $("start-box").hidden = false;
      return;
    }
    $("stop").hidden = false;
    void wake.keep();
    if (video) {
      const preview = $<HTMLVideoElement>("preview");
      preview.srcObject = link.stream;
      preview.hidden = false;
      void preview.play();
    }
    meter(link.stream);
  };
  $("start-mic").onclick = () => start(false);
  $("start-cam").onclick = () => start(true);
  $("stop").onclick = () => {
    link?.stop();
    void wake.release();
    $("stop").hidden = true;
    $("level").hidden = true;
    $("status").textContent = "Stopped.";
    $("start-box").hidden = false;
  };
}

/** A small level bar, so the singer sees the phone hears them. */
function meter(stream: MediaStream): void {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  $("level").hidden = false;
  const tick = () => {
    analyser.getFloatTimeDomainData(samples);
    const rms = Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length);
    ($("level").firstElementChild as HTMLElement).style.width = `${Math.min(100, rms * 400)}%`;
    if (!$("level").hidden) requestAnimationFrame(tick);
    else void context.close();
  };
  tick();
}
