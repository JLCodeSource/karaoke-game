// Pure lyric helpers: group timed words into lines and find the active line/word.

import type { LyricLine, Word } from "./types.js";

export interface NormalizedLyrics {
  words: Word[];
  timed: boolean;
}

/** A lyric entry as the API may send it: a word, a plain string, or something untimed. */
type RawWord = { text?: unknown; start?: unknown; duration?: unknown };

/**
 * Normalise whatever the API returns for lyrics into timed words.
 * Accepts [{text,start,duration}], that list wrapped as {lyrics: [...]} (a wrapped document shape
 * is also accepted), or plain strings / untimed entries (in which case `timed` is false and timings are spread evenly
 * over `duration`).
 */
export function normalizeLyrics(raw: unknown, duration = 0): NormalizedLyrics {
  const list: unknown = Array.isArray(raw) ? raw : (raw as { lyrics?: unknown } | null | undefined)?.lyrics;
  const items: unknown[] = Array.isArray(list) ? list : [];
  const isTimed = (w: unknown): w is RawWord & { start: number } =>
    !!w && typeof w === "object" && typeof (w as RawWord).start === "number" && Number.isFinite((w as RawWord).start);
  if (items.length > 0 && items.every(isTimed)) {
    const words: Word[] = items
      .filter(isTimed)
      .map((w) => ({
        text: String(w.text ?? "").trim(),
        start: w.start,
        duration: typeof w.duration === "number" && Number.isFinite(w.duration) ? w.duration : 0.4,
      }))
      .filter((w) => w.text)
      .sort((a, b) => a.start - b.start);
    return { words, timed: true };
  }
  const texts = items.map((w) => (typeof w === "string" ? w : String((w as RawWord | null)?.text ?? ""))).map((s) => s.trim()).filter(Boolean);
  const slot = duration > 0 && texts.length ? duration / texts.length : 0.5;
  return { words: texts.map((text, i) => ({ text, start: i * slot, duration: slot })), timed: false };
}

/**
 * Group words into display lines, breaking on long gaps or max word count. An item that is already a whole line
 * (it has spaces in it) becomes a line of its own.
 */
export function groupWordsIntoLines(words: readonly Word[], { maxGap = 1.2, maxWords = 8 }: { maxGap?: number; maxWords?: number } = {}): LyricLine[] {
  const lines: LyricLine[] = [];
  let cur: LyricLine | null = null;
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
    const last: Word | undefined = cur?.words[cur.words.length - 1];
    const prevEnd = last ? last.start + last.duration : 0;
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

/**
 * Give each line the word times the API sent (`lyric_words`: from the alignment or from LRCLIB) in place of the even
 * spread: a word belongs to the last line that starts at or before it. A line that gets no words keeps its own.
 */
export function withWordTimes(lines: readonly LyricLine[], raw: unknown): LyricLine[] {
  const { words, timed } = normalizeLyrics(raw);
  if (!timed || lines.length === 0) return [...lines];
  const given: Word[][] = lines.map(() => []);
  for (const w of words) {
    const i = activeLineIndex(lines, w.start + 1e-6);
    (given[Math.max(0, i)] ?? []).push(w);
  }
  return lines.map((line, i) => {
    const own = given[i] ?? [];
    return own.length === 0 ? line : { ...line, words: own };
  });
}

/** Index of the line active at time t: the last line that has started; -1 before the first. */
export function activeLineIndex(lines: readonly { start: number }[], t: number): number {
  let lo = 0;
  let hi = lines.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if ((lines[mid]?.start ?? Infinity) <= t) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return ans;
}

/** Index of the word being sung within a line (-1 if none has started). */
export function activeWordIndex(line: { words: readonly Word[] } | null | undefined, t: number): number {
  if (!line) return -1;
  let ans = -1;
  for (let i = 0; i < line.words.length; i++) if ((line.words[i]?.start ?? Infinity) <= t) ans = i;
  return ans;
}
