// Share links for a recording (karaoke-video-share-link): the owner makes, lists and revokes them.
const sharesUrl = (recordingId) => `/api/v1/recordings/${encodeURIComponent(recordingId)}/shares`;
async function ok(res, doing) {
    if (!res.ok)
        throw new Error(`Could not ${doing} (${res.status})`);
    return res;
}
export async function createShare(recordingId, expiresInDays) {
    const res = await fetch(sharesUrl(recordingId), {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expires_in_days: expiresInDays }),
    });
    return (await (await ok(res, "make the link")).json());
}
export async function listShares(recordingId) {
    const res = await ok(await fetch(sharesUrl(recordingId), { credentials: "same-origin" }), "list the links");
    return (await res.json()).shares;
}
export async function revokeShare(shareId) {
    await ok(await fetch(`/api/v1/shares/${encodeURIComponent(shareId)}`, { method: "DELETE", credentials: "same-origin" }), "revoke the link");
}
