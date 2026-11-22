// The player's "Use phone" box: shows the QR code, and hands the phone's stream to `onStream(stream, link)`.
import { openPhoneLink } from "./phone.js";

const $ = (id) => document.getElementById(id);
const STATES = {
  waiting: "Scan with your phone's camera, then tap Start microphone.",
  connected: "Phone connected.",
  left: "Phone disconnected. Scan again to reconnect.",
};

export function setupPhoneBox(onStream) {
  let link = null;
  $("phone").onclick = async () => {
    if (link) return;
    $("phone").disabled = true;
    try {
      link = await openPhoneLink({
        onState: (state) => ($("phone-status").textContent = STATES[state]),
        onStream: (stream) => {
          $("phone-video").hidden = stream.getVideoTracks().length === 0;
          $("phone-video").srcObject = stream;
          $("phone-video").play().catch(() => {});
          onStream(stream, link);
        },
      });
      $("phone-qr").innerHTML = link.qrSvg;
      $("phone-link").textContent = link.joinUrl.split("#")[0];
      $("phone-box").hidden = false;
    } catch (e) {
      $("status").textContent = e.message;
      $("phone").disabled = false;
    }
  };
}
