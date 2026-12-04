// The recordings page's tests: the element ids recordings.html declares, and the page opened against a fake API.
import { installPage, setGlobal, settle, type FakePage } from "./fake-dom.ts";
import { reply } from "./helpers.ts";
import type { Recording } from "../js/recordings.js";

export const RECORDINGS_IDS: readonly string[] = ["signed-out", "signed-in", "me", "recording-list", "empty", "message"];

export interface OpenedPage {
  page: FakePage;
  /** Every request, as "METHOD url". */
  sent: string[];
  /** What the fake server lists now (a test may change it). */
  recordings: Recording[];
  /** The status the next DELETE answers with (204 removes the recording). */
  deleteStatus: number;
}

/** Install the page's elements and a fake API, then load the page module. */
export async function openRecordingsPage({ signedIn = true, recordings = [] }: { signedIn?: boolean; recordings?: Recording[] } = {}): Promise<OpenedPage> {
  const opened: OpenedPage = { page: installPage(RECORDINGS_IDS), sent: [], recordings, deleteStatus: 204 };
  setGlobal("fetch", async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    opened.sent.push(`${method} ${url}`);
    if (url === "/api/v1/me") return signedIn ? reply({ player_id: "p1", name: "Ann" }) : reply({ detail: "Not signed in" }, { status: 401 });
    if (url.startsWith("/api/v1/me/recordings") && method === "GET") return reply({ recordings: opened.recordings });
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
