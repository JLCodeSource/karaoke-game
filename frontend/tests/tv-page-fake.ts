// The TV page (tv.html) as its tests need it: an element for each id it declares, with the ones that start hidden.
import { installPage, type FakePage } from "./fake-dom.ts";

const IDS = ["tv-root", "tv-frame", "tv-idle", "tv-who", "tv-song", "tv-score-box", "tv-score-label", "tv-score", "tv-upnext", "tv-upnext-empty", "tv-now-tag", "tv-more", "tv-remote-link", "tv-qr", "tv-remote-code", "tv-join-status", "tv-remote-note", "tv-secure-note", "tv-secure-switch", "tv-problem", "tv-no-host", "tv-start-box", "tv-start", "tv-video-box", "tv-video", "tv-video-mode", "tv-rec", "tv-boards", "tv-night", "tv-night-leaders", "tv-song-board-box", "tv-song-board-title", "tv-song-board", "tv-link"];

export const tvPageIds: readonly string[] = IDS;

export function installTvPage(): FakePage {
  const page = installPage(IDS, { "tv-frame": "iframe", "tv-upnext": "ol", "tv-night": "ol", "tv-song-board": "ol", "tv-start": "button", "tv-secure-switch": "a", "tv-video": "video", "tv-video-mode": "select" });
  for (const id of ["tv-frame", "tv-score-box", "tv-start-box", "tv-problem", "tv-no-host", "tv-more", "tv-video-box", "tv-remote-note", "tv-secure-note", "tv-secure-switch", "tv-rec", "tv-boards", "tv-link"]) page.el(id).hidden = true;
  return page;
}
