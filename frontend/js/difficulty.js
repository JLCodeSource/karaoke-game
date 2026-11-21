// A song's difficulty as the song list shows it (pure).

/** "★★★☆☆" for 3 of 5 stars; "" when the song has no rating yet. */
export function stars(difficulty) {
  const n = Math.round(difficulty?.stars ?? 0);
  if (n < 1) return "";
  const shown = Math.min(5, n);
  return "★".repeat(shown) + "☆".repeat(5 - shown);
}

/** The facts behind the stars, for a tooltip. */
export function describeDifficulty(difficulty) {
  if (!difficulty?.stars) return "";
  const parts = [];
  if (difficulty.lowest && difficulty.highest) parts.push(`${difficulty.lowest} to ${difficulty.highest} (${difficulty.range_semitones} semitones)`);
  if (Number.isFinite(difficulty.notes_per_second)) parts.push(`${difficulty.notes_per_second} notes a second`);
  if (Number.isFinite(difficulty.longest_note)) parts.push(`longest note ${difficulty.longest_note} s`);
  return `Difficulty ${difficulty.stars} of 5${parts.length ? `: ${parts.join(", ")}` : ""}`;
}
