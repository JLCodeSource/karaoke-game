// The separation options a song has, for the player's selector (GET /api/v1/songs/{id}/stems, docs/api.md). The stems of
// any option can be played without making it the song's active one: the data routes take ?option=.
/** What the song has stems for; null when the server cannot say (the selector then stays hidden). */
export async function fetchStemOptions(songId, { base = "", fetchImpl = fetch } = {}) {
    try {
        const res = await fetchImpl(`${base}/api/v1/songs/${encodeURIComponent(songId)}/stems`);
        return res.ok ? (await res.json()) : null;
    }
    catch {
        return null;
    }
}
/** The backing track and the guide vocals made with `option`. */
export function stemUrls(songId, option, base = "") {
    const query = `${encodeURIComponent(songId)}?option=${encodeURIComponent(option)}`;
    return { music: `${base}/data/accompaniment/${query}`, guide: `${base}/data/vocals/${query}` };
}
/** An option's name as the selector shows it. */
export function describeOption(name) {
    return name === "supplied" ? "Supplied with the song" : name.charAt(0).toUpperCase() + name.slice(1);
}
export function switchStems(_elements, _urls) { }
