// The recordings page (recordings.html): a signed-in player's audio takes and videos, each with a player.
// Everything from the server goes in as text (textContent, src), never as markup.
import { byId as $, makeButton } from "./dom.js";
import { whoAmI } from "./account.js";
import { fetchSong } from "./api.js";
import { describeError } from "./errors.js";
import { createShare, listShares, revokeShare } from "./shares.js";
import { deleteRecording, mediaPlayer, myRecordings, recordingUrl } from "./recordings.js";
const KIND_NAMES = { audio: "Audio take", video: "Video" };
/** Song id to "Title - Artist", for the songs the listed recordings are of. */
const songNames = new Map();
/** "Video of Paper Moons - The Invented": what the row is, also how its buttons are spoken. */
const describe = (recording) => `${KIND_NAMES[recording.kind]} of ${songNames.get(recording.song_id) ?? recording.song_id}`;
/** Learn the names of songs not yet asked about. One that cannot be read (deleted, say) stays named by its id. */
async function nameSongs(recordings) {
    const unknown = new Set(recordings.map((r) => r.song_id).filter((id) => !songNames.has(id)));
    await Promise.all([...unknown].map(async (id) => {
        try {
            const song = await fetchSong(id);
            songNames.set(id, song.artist ? `${song.title} - ${song.artist}` : song.title);
        }
        catch {
            songNames.set(id, id);
        }
    }));
}
/** A button that a style rule or test can find by class. */
function classed(className, el) {
    el.className = className;
    return el;
}
function row(recording) {
    const li = document.createElement("li");
    const what = document.createElement("p");
    what.className = "what";
    const when = document.createElement("span");
    when.className = "when";
    when.textContent = ` · ${new Date(recording.created_at * 1000).toLocaleString()}`;
    what.append(describe(recording), when);
    const media = mediaPlayer(recording.kind, recordingUrl(recording.recording_id));
    li.append(what, media, ...deleteButtons(recording, li), ...sharing(recording));
    return li;
}
/** Delete, which asks first: "Delete for good" sends it, "Keep" changes nothing. */
function deleteButtons(recording, li) {
    const asking = (on) => {
        start.hidden = on;
        confirm.hidden = !on;
        keep.hidden = !on;
    };
    const name = describe(recording);
    const start = classed("delete", makeButton("Delete", `Delete the ${name}`, () => asking(true)));
    const keep = classed("keep", makeButton("Keep", `Keep the ${name}`, () => asking(false)));
    const confirm = classed("confirm-delete danger", makeButton("Delete for good", `Delete the ${name} for good`, async () => {
        try {
            await deleteRecording(recording.recording_id);
            li.remove();
            $("message").textContent = "Deleted.";
            $("empty").hidden = $("recording-list").children.length > 0;
        }
        catch (err) {
            asking(false);
            $("message").textContent = describeError(err);
        }
    }));
    asking(false);
    return [start, confirm, keep];
}
async function show() {
    const me = await whoAmI();
    $("signed-out").hidden = Boolean(me);
    $("signed-in").hidden = !me;
    if (!me)
        return;
    $("me").textContent = me.name;
    await showList();
}
/** The chosen kind: "" (everything), "audio" or "video". */
const chosenKind = () => {
    const value = $("kind").value;
    return value === "audio" || value === "video" ? value : undefined;
};
async function showList() {
    const kind = chosenKind();
    const recordings = await myRecordings(undefined, kind ? { kind } : {});
    await nameSongs(recordings);
    $("recording-list").replaceChildren(...recordings.map(row));
    $("empty").hidden = recordings.length > 0;
}
$("kind").onchange = () => showList();
void show();
/** Run a share action; if the server refuses, say why in #message. */
async function reporting(action) {
    try {
        await action();
    }
    catch (err) {
        $("message").textContent = describeError(err);
    }
}
const EXPIRY_CHOICES = [["", "Never (until revoked)"], ["1", "In 1 day"], ["7", "In 7 days"], ["30", "In 30 days"]];
const dateOf = (seconds) => new Date(seconds * 1000).toLocaleDateString();
/** When a new link stops working: never, or after 1, 7 or 30 days ("" or the days). */
function expirySelect() {
    const expiry = document.createElement("select");
    expiry.className = "expiry";
    expiry.setAttribute("aria-label", "The link expires");
    for (const [value, text] of EXPIRY_CHOICES) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = text;
        expiry.append(option);
    }
    return expiry;
}
/** Where a new link is shown, once, to copy: read-only, hidden until there is one. */
function linkField() {
    const link = document.createElement("input");
    link.className = "link";
    link.setAttribute("readonly", "");
    link.setAttribute("aria-label", "The new link: anyone with it can watch this recording");
    link.hidden = true;
    return link;
}
/** Share: a panel to make a private link to this recording, and to see and revoke its links. */
function sharing(recording) {
    const name = describe(recording);
    const panel = document.createElement("div");
    panel.className = "share-panel";
    panel.hidden = true;
    const expiry = expirySelect();
    const link = linkField();
    const links = document.createElement("ul");
    links.className = "links";
    const none = document.createElement("p");
    none.className = "no-links";
    none.textContent = "No links yet.";
    const showLinks = (shares) => {
        links.replaceChildren(...shares.map((share) => linkRow(share, name, refresh)));
        none.hidden = shares.length > 0;
    };
    const refresh = async () => showLinks(await listShares(recording.recording_id));
    const make = classed("make-link", makeButton("Make a link", `Make a link to the ${name}`, async () => {
        await reporting(async () => {
            const made = await createShare(recording.recording_id, expiry.value ? Number(expiry.value) : null);
            link.value = `${location.origin}${made.path}`;
            link.hidden = false;
            await refresh();
        });
    }));
    panel.append(expiry, make, link, links, none);
    const open = classed("share", makeButton("Share", `Share the ${name}`, async () => {
        panel.hidden = !panel.hidden;
        if (!panel.hidden)
            await reporting(refresh);
    }));
    return [open, panel];
}
function linkRow(share, name, refresh) {
    const li = document.createElement("li");
    const until = share.expires_at === null ? "works until revoked" : `expires ${dateOf(share.expires_at)}`;
    li.append(`Link made ${dateOf(share.created_at)}, ${until} `);
    li.append(classed("revoke", makeButton("Revoke", `Revoke a link to the ${name}`, async () => {
        await reporting(async () => {
            await revokeShare(share.share_id);
            await refresh();
        });
    })));
    return li;
}
