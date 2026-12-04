// Share links for a recording (karaoke-video-share-link): the owner makes, lists and revokes them.

export interface Share {
  share_id: string;
  recording_id: string;
  /** Seconds since the epoch. */
  created_at: number;
  /** Seconds since the epoch, or null for a link that works until it is revoked. */
  expires_at: number | null;
}

export interface NewShare {
  share: Share;
  /** Shown this once: the server keeps only its hash. */
  token: string;
  /** The viewer's path with the token in its fragment: /watch.html#<token>. */
  path: string;
}

const sharesUrl = (recordingId: string): string => `/api/v1/recordings/${encodeURIComponent(recordingId)}/shares`;

async function ok(res: Response, doing: string): Promise<Response> {
  if (!res.ok) throw new Error(`Could not ${doing} (${res.status})`);
  return res;
}

export async function createShare(recordingId: string, expiresInDays: number | null): Promise<NewShare> {
  const res = await fetch(sharesUrl(recordingId), {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ expires_in_days: expiresInDays }),
  });
  return (await (await ok(res, "make the link")).json()) as NewShare;
}

export async function listShares(recordingId: string): Promise<Share[]> {
  const res = await ok(await fetch(sharesUrl(recordingId), { credentials: "same-origin" }), "list the links");
  return ((await res.json()) as { shares: Share[] }).shares;
}

export async function revokeShare(shareId: string): Promise<void> {
  await ok(await fetch(`/api/v1/shares/${encodeURIComponent(shareId)}`, { method: "DELETE", credentials: "same-origin" }), "revoke the link");
}
