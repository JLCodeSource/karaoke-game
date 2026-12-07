// Share links for a recording (karaoke-video-share-link): the owner makes, lists and revokes them.
import { ensureOk } from "./errors.js";
const sharesUrl = (recordingId) => `/api/v1/recordings/${encodeURIComponent(recordingId)}/shares`;
export async function createShare(recordingId, expiresInDays) {
    const res = await fetch(sharesUrl(recordingId), {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expires_in_days: expiresInDays }),
    });
    ensureOk(res, "make the link");
    return (await res.json());
}
export async function listShares(recordingId) {
    const res = await fetch(sharesUrl(recordingId), { credentials: "same-origin" });
    ensureOk(res, "list the links");
    return (await res.json()).shares;
}
export async function revokeShare(shareId) {
    const res = await fetch(`/api/v1/shares/${encodeURIComponent(shareId)}`, { method: "DELETE", credentials: "same-origin" });
    ensureOk(res, "revoke the link");
}
