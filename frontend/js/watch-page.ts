// The viewer page (watch.html): whoever holds a share link watches that one recording, and nothing else.
// The token rides in the link's fragment (#...), which browsers never send to a server; the page sends it only to
// the share routes (karaoke-video-share-link; docs/security/recording-share-links.md).
import { byId as $ } from "./dom.js";

const TOKEN = /^[A-Za-z0-9_-]{43}$/; // what secrets.token_urlsafe(32) makes

interface Shared {
  kind: "audio" | "video";
  content_type: string;
  created_at: number;
}

async function show(): Promise<void> {
  const token = location.hash.slice(1);
  if (!TOKEN.test(token)) {
    $("message").textContent = "This link is incomplete: copy the whole link and try again.";
    return;
  }
  const res = await fetch(`/api/v1/shared/${token}`, { credentials: "omit" });
  if (!res.ok) {
    $("message").textContent = "This link does not work any more.";
    return;
  }
  const shared = (await res.json()) as Shared;
  const media = document.createElement(shared.kind === "video" ? "video" : "audio");
  media.setAttribute("controls", "");
  media.setAttribute("preload", "metadata");
  media.src = `/api/v1/shared/${token}/media`;
  $("player").replaceChildren(media);
  $("when").textContent = `Recorded ${new Date(shared.created_at * 1000).toLocaleDateString()}`;
}

void show();
