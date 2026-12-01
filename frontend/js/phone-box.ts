// The player's "Use phone" box: shows the QR code, and hands the phone's stream to `onStream(stream, link)`.
import { byId as $ } from "./dom.js";
import { describeError } from "./errors.js";
import { openPhoneLink, type LinkState, type PhoneLink } from "./phone.js";

const STATES: Record<LinkState, string> = {
  waiting: "Scan with your phone's camera, then tap Start microphone.",
  connected: "Phone connected.",
  left: "Phone disconnected. Scan again to reconnect.",
};

export interface PhoneBoxOptions {
  /** Where the phone's video goes (the TV page); null withdraws it. Default: the TV page that frames this player, if any. */
  publishVideo?: (stream: MediaStream | null) => void;
  /** A stream of just these tracks (default `new MediaStream(tracks)`). */
  makeStream?: (tracks: MediaStreamTrack[]) => MediaStream;
}

export function setupPhoneBox(onStream: (stream: MediaStream, link: PhoneLink | null) => void, _options: PhoneBoxOptions = {}): void {
  let link: PhoneLink | null = null;
  const button = $<HTMLButtonElement>("phone");
  button.onclick = async () => {
    if (link) return;
    button.disabled = true;
    try {
      link = await openPhoneLink({
        onState: (state) => ($("phone-status").textContent = STATES[state]),
        onStream: (stream) => {
          const video = $<HTMLVideoElement>("phone-video");
          video.hidden = stream.getVideoTracks().length === 0;
          video.srcObject = stream;
          video.play().catch(() => {});
          onStream(stream, link);
        },
      });
      $("phone-qr").innerHTML = link.qrSvg;
      $("phone-link").textContent = link.joinUrl.split("#")[0] ?? "";
      $("phone-box").hidden = false;
    } catch (e) {
      $("status").textContent = describeError(e);
      button.disabled = false;
    }
  };
}
