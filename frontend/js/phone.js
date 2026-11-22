// A phone as the microphone and camera. The player opens a room on the server (QR code with the join link), the phone
// page opens the same room, and the phone's tracks reach the player over WebRTC (LAN, no STUN/TURN). The server only
// relays the signalling (see karaoke_app/phone_routes.py). The player gets a plain MediaStream, the same kind a local
// getUserMedia gives, so `startMic(onFrame, { stream })` and the recorder (`createRecorder(stream)`) work on it as is.

export const ROOMS_URL = "/api/v1/phone/rooms";
export const RTC_CONFIG = { iceServers: [] }; // host candidates only: same network

/** `ws(s)://host/api/v1/phone/rooms/<room>/ws?role=...&token=...` for a page at `origin`. */
export function roomSocketUrl(origin, room, role, token) {
  const url = new URL(`${ROOMS_URL}/${encodeURIComponent(room)}/ws`, origin);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.search = new URLSearchParams({ role, token }).toString();
  return url.toString();
}

/** `{ room, token }` from the phone page's `#room=..&token=..`, or null when either is missing. */
export function parseJoinHash(hash) {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const room = params.get("room");
  const token = params.get("token");
  return room && token ? { room, token } : null;
}

/** One-way network delay (seconds) from getStats() reports: half the round trip plus the receiver's jitter buffer. */
export function delayFromStats(reports) {
  let rtt = 0;
  let jitterBuffer = 0;
  for (const r of reports) {
    if (r.type === "candidate-pair" && r.nominated && typeof r.currentRoundTripTime === "number") rtt = r.currentRoundTripTime;
    if (r.type === "inbound-rtp" && r.kind === "audio" && r.jitterBufferEmittedCount > 0) {
      jitterBuffer = r.jitterBufferDelay / r.jitterBufferEmittedCount;
    }
  }
  return rtt / 2 + jitterBuffer;
}

/** A socket that tells `onPeer("joined"|"left")` and `onMessage(object)`; `send(object)`; `close()`. */
function openSocket(url, { onPeer, onMessage, onClose, WebSocketImpl = WebSocket }) {
  const socket = new WebSocketImpl(url);
  socket.onmessage = ({ data }) => {
    if (typeof data !== "string") return;
    const message = JSON.parse(data);
    if (message.type === "peer") onPeer(message.state);
    else onMessage(message);
  };
  socket.onclose = (event) => onClose?.(event.code);
  return { send: (object) => socket.send(JSON.stringify(object)), close: () => socket.close() };
}

/**
 * Player side. Opens a room and resolves to `{ joinUrl, qrSvg, stop, networkDelay }` at once; `onStream(stream)` runs
 * when a phone's media arrives (again after a reconnect), `onState("waiting"|"connected"|"left")` as it changes.
 */
export async function openPhoneLink({ onStream, onState, fetchImpl = fetch, origin = location.origin, ...impls }) {
  const response = await fetchImpl(ROOMS_URL, { method: "POST" });
  if (!response.ok) throw new Error(`Could not open a phone link (${response.status})`);
  const { room, player_token: token, join_url: joinUrl, qr_svg: qrSvg } = await response.json();
  const RTC = impls.RTCPeerConnectionImpl ?? RTCPeerConnection;
  let pc = null;
  let socket = null;
  const closePc = () => {
    pc?.close();
    pc = null;
  };
  socket = openSocket(roomSocketUrl(origin, room, "player", token), {
    WebSocketImpl: impls.WebSocketImpl,
    onPeer: (state) => {
      if (state === "left") {
        closePc();
        onState("left");
      } else onState("waiting");
    },
    onMessage: async (message) => {
      if (message.type === "offer") {
        closePc();
        pc = new RTC(RTC_CONFIG);
        pc.ontrack = ({ streams }) => onStream(streams[0]);
        pc.onicecandidate = ({ candidate }) => candidate && socket.send({ type: "candidate", candidate });
        pc.onconnectionstatechange = () => pc && pc.connectionState === "connected" && onState("connected");
        await pc.setRemoteDescription(message.description);
        await pc.setLocalDescription(await pc.createAnswer());
        socket.send({ type: "answer", description: pc.localDescription });
      } else if (message.type === "candidate" && pc) {
        await pc.addIceCandidate(message.candidate);
      }
    },
  });
  onState("waiting");
  return {
    joinUrl,
    qrSvg,
    async networkDelay() {
      return pc ? delayFromStats([...(await pc.getStats()).values()]) : 0;
    },
    stop() {
      closePc();
      socket.close();
    },
  };
}

/**
 * Phone side (call from a tap, for the permission prompts). Sends the microphone, and the camera when `video`, to the
 * player. Resolves to `{ stream, stop }`; `onState("waiting"|"connected"|"left"|"closed")` as it changes. It offers
 * anew whenever the player (re)joins, so either side can reload.
 */
export async function joinAsPhone({ room, token, video, onState, origin = location.origin, mediaDevices = navigator.mediaDevices, ...impls }) {
  const stream = await mediaDevices.getUserMedia({
    audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    video: video ? { facingMode: "user", width: { ideal: 640 } } : false,
  });
  const RTC = impls.RTCPeerConnectionImpl ?? RTCPeerConnection;
  let pc = null;
  let socket = null;
  const offer = async () => {
    pc?.close();
    pc = new RTC(RTC_CONFIG);
    stream.getTracks().forEach((track) => pc.addTrack(track, stream));
    pc.onicecandidate = ({ candidate }) => candidate && socket.send({ type: "candidate", candidate });
    pc.onconnectionstatechange = () => pc && pc.connectionState === "connected" && onState("connected");
    await pc.setLocalDescription(await pc.createOffer());
    socket.send({ type: "offer", description: pc.localDescription });
  };
  socket = openSocket(roomSocketUrl(origin, room, "phone", token), {
    WebSocketImpl: impls.WebSocketImpl,
    onPeer: (state) => {
      if (state === "joined") offer();
      else onState("left");
    },
    onMessage: async (message) => {
      if (message.type === "answer" && pc) await pc.setRemoteDescription(message.description);
      else if (message.type === "candidate" && pc) await pc.addIceCandidate(message.candidate);
    },
    onClose: (code) => onState(code === 4401 || code === 4404 ? "refused" : "closed"),
  });
  onState("waiting");
  return {
    stream,
    stop() {
      pc?.close();
      socket.close();
      stream.getTracks().forEach((track) => track.stop());
    },
  };
}
