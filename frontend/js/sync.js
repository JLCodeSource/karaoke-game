// Pure lyric helpers: group timed words into lines and find the active line/word.

/**
 * Normalise whatever the API returns for lyrics into timed words.
 * Accepts [{text,start,duration}], that list wrapped as {lyrics: [...]} (a wrapped document shape
 * is also accepted), or plain strings / untimed entries (in which case `timed` is false and timings are spread evenly
 * over `duration`).
 */
export function normalizeLyrics(raw, duration = 0) {
  const list = Array.isArray(raw) ? raw : raw?.lyrics;
  const items = Array.isArray(list) ? list : [];
  const timed = items.length > 0 && items.every((w) => w && typeof w === "object" && Number.isFinite(w.start));
  if (timed) {
    const words = items
      .map((w) => ({ text: String(w.text ?? "").trim(), start: w.start, duration: Number.isFinite(w.duration) ? w.duration : 0.4 }))
      .filter((w) => w.text)
      .sort((a, b) => a.start - b.start);
    return { words, timed: true };
  }
  const texts = items.map((w) => (typeof w === "string" ? w : String(w?.text ?? ""))).map((s) => s.trim()).filter(Boolean);
  const slot = duration > 0 && texts.length ? duration / texts.length : 0.5;
  return { words: texts.map((text, i) => ({ text, start: i * slot, duration: slot })), timed: false };
}

/**
 * Group words into display lines, breaking on long gaps or max word count. An item that is already a whole line
 * (it has spaces in it) becomes a line of its own.
 */
export function groupWordsIntoLines(words, { maxGap = 1.2, maxWords = 8 } = {}) {
  const lines = [];
  let cur = null;
  for (const w of words) {
    if (/\s/.test(w.text)) {
      // A whole timed line (as LRC lyrics come): a line of its own, its words spread evenly over its time.
      const parts = w.text.split(/\s+/);
      const step = w.duration / parts.length;
      const spread = parts.map((text, i) => ({ text, start: w.start + i * step, duration: step }));
      lines.push({ words: spread, start: w.start, end: w.start + w.duration, text: "" });
      cur = null;
      continue;
    }
    const prevEnd = cur ? cur.words[cur.words.length - 1].start + cur.words[cur.words.length - 1].duration : 0;
    if (!cur || w.start - prevEnd > maxGap || cur.words.length >= maxWords) {
      cur = { words: [], start: w.start, end: w.start + w.duration, text: "" };
      lines.push(cur);
    }
    cur.words.push(w);
    cur.end = Math.max(cur.end, w.start + w.duration);
  }
  for (const l of lines) l.text = l.words.map((w) => w.text).join(" ");
  return lines;
}

/** Index of the line active at time t: the last line that has started; -1 before the first. */
export function activeLineIndex(lines, t) {
  let lo = 0;
  let hi = lines.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lines[mid].start <= t) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return ans;
}

/** Index of the word being sung within a line (-1 if none has started). */
export function activeWordIndex(line, t) {
  if (!line) return -1;
  let ans = -1;
  for (let i = 0; i < line.words.length; i++) if (line.words[i].start <= t) ans = i;
  return ans;
}
