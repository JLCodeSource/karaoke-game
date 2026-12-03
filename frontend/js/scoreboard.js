// The night's scoreboard for the TV: each singer's results since the TV's night began (GET /api/v1/scoreboard/night).
/** How long a night lasts on one TV: a TV left on past this starts a new one. */
export const NIGHT_HOURS = 12;
export async function nightBoard(_since, _options = {}) {
    return [];
}
export function nightLeaders(_entries) {
    return { bestCombo: null, mostPerfects: null };
}
export function nightStart(_storage, now) {
    return new Date(now);
}
