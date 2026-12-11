// The recordings page's tests: the element ids recordings.html declares, and the page opened against a fake API.
import { installPage, setGlobal, settle, type FakeElement, type FakePage } from "./fake-dom.ts";
import { reply } from "./helpers.ts";
import type { Recording } from "../js/recordings.js";

export const RECORDINGS_IDS: readonly string[] = ["signed-out", "signed-in", "me", "recording-list", "empty", "message", "kind"];

export interface OpenedPage {
  page: FakePage;
  /** Every request, as "METHOD url". */
  sent: string[];
  /** What the fake server lists now (a test may change it). */
  recordings: Recording[];
  /** The status the next DELETE answers with (204 removes the recording). */
  deleteStatus: number;
  /** The share links the fake server holds. */
  shares: FakeShare[];
  /** The JSON bodies the page sent, in order. */
  bodies: unknown[];
  /** When set, every share route answers with this status instead (a refusal). */
  shareRefusal: number | null;
}

/** What the fake server knows of a song; a song it was not given answers 404, as a deleted one does. */
export type FakeSongs = Record<string, { title: string; artist?: string }>;

export interface FakeShare {
  share_id: string;
  recording_id: string;
  created_at: number;
  expires_at: number | null;
}

export const SHARE_TOKEN = "Abc_-0123456789abcdefghijklmnopqrstuvwxyzAB"; // invented, in the shape the server makes

/** The fake server's list, narrowed by `?kind=` as the real one is. */
function listed(url: string, recordings: Recording[]): Recording[] {
  const kind = new URL(url, "http://game.test").searchParams.get("kind");
  return kind ? recordings.filter((r) => r.kind === kind) : recordings;
}

/** Install the page's elements and a fake API, then load the page module. */
export async function openRecordingsPage({ signedIn = true, recordings = [], songs = {} }: { signedIn?: boolean; recordings?: Recording[]; songs?: FakeSongs } = {}): Promise<OpenedPage> {
  const opened: OpenedPage = { page: installPage(RECORDINGS_IDS, { kind: "select" }), sent: [], recordings, deleteStatus: 204, shares: [], bodies: [], shareRefusal: null };
  setGlobal("location", { origin: "https://game.test", hash: "", search: "" });
  setGlobal("fetch", async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    opened.sent.push(`${method} ${url}`);
    if (url === "/api/v1/me") return signedIn ? reply({ player_id: "p1", name: "Ann" }) : reply({ detail: "Not signed in" }, { status: 401 });
    const song = url.match(/^\/songs\/([^/]+)$/);
    if (song && method === "GET") {
      const known = songs[decodeURIComponent(song[1] ?? "")];
      return known ? reply({ song_id: song[1], ...known }) : reply({ detail: "Not found" }, { status: 404 });
    }
    if (url.startsWith("/api/v1/me/recordings") && method === "GET") return reply({ recordings: listed(url, opened.recordings) });
    if (init?.body) opened.bodies.push(JSON.parse(String(init.body)));
    if (opened.shareRefusal !== null && /\/shares(\/|$)/.test(url)) return reply({ detail: "No" }, { status: opened.shareRefusal });
    const shares = url.match(/^\/api\/v1\/recordings\/([^/]+)\/shares$/);
    if (shares && method === "GET") return reply({ shares: opened.shares.filter((s) => s.recording_id === shares[1]) });
    if (shares && method === "POST") {
      const days = (opened.bodies.at(-1) as { expires_in_days: number | null }).expires_in_days;
      const share = { share_id: `s${opened.shares.length + 1}`, recording_id: shares[1] ?? "", created_at: 1_700_000_000, expires_at: days ? 1_700_000_000 + days * 86400 : null };
      opened.shares.push(share);
      return reply({ share, token: SHARE_TOKEN, path: `/watch.html#${SHARE_TOKEN}` }, { status: 201 });
    }
    const revoke = url.match(/^\/api\/v1\/shares\/([^/]+)$/);
    if (revoke && method === "DELETE") {
      opened.shares = opened.shares.filter((s) => s.share_id !== revoke[1]);
      return new Response(null, { status: 204 });
    }
    const one = url.match(/^\/api\/v1\/recordings\/([^/]+)$/);
    if (one && method === "DELETE") {
      if (opened.deleteStatus !== 204) return reply({ detail: "No" }, { status: opened.deleteStatus });
      opened.recordings = opened.recordings.filter((r) => r.recording_id !== one[1]);
      return new Response(null, { status: 204 });
    }
    throw new Error(`unexpected ${method} ${url}`);
  });
  await import("../js/recordings-page.js");
  await settle(5);
  return opened;
}

/** A row's player: its <video> or its <audio>. */
export const mediaOf = (row: FakeElement | undefined): FakeElement | null => row?.querySelector("video") ?? row?.querySelector("audio") ?? null;
