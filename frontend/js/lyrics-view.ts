import { activeLineIndex, activeWordIndex } from "./sync.js";
import type { LyricLine } from "./types.js";

export interface LyricsView {
  lineEls: HTMLParagraphElement[];
  update(t: number): void;
  timed: boolean;
}

/** Renders lines into `el`; update(t) highlights the active line and word. */
export function createLyricsView(el: HTMLElement, lines: readonly LyricLine[], { timed = true }: { timed?: boolean } = {}): LyricsView {
  el.textContent = "";
  const lineEls = lines.map((l, i) => {
    const p = document.createElement("p");
    p.className = "lyric-line";
    p.dataset.index = String(i);
    p.setAttribute("tabindex", "0");
    p.setAttribute("role", "button"); // pressed: the line is in the practice loop
    p.setAttribute("aria-pressed", "false");
    p.append(...l.words.flatMap((w, j) => {
      const s = document.createElement("span");
      s.className = "lyric-word";
      s.textContent = w.text;
      return j ? [" ", s] : [s];
    }));
    el.append(p);
    return p;
  });
  let cur = -2;
  let curWord = -2;
  return {
    lineEls,
    update(t) {
      const i = activeLineIndex(lines, t);
      if (i !== cur) {
        lineEls[cur]?.classList.remove("active");
        lineEls[i]?.classList.add("active");
        lineEls[i]?.scrollIntoView({ block: "center", behavior: "smooth" });
        cur = i;
        curWord = -2;
      }
      const line = lines[i];
      const wi = i >= 0 ? activeWordIndex(line, t) : -1;
      if (wi !== curWord && i >= 0) {
        const spans = lineEls[i]?.querySelectorAll(".lyric-word") ?? [];
        spans.forEach((s, k) => s.classList.toggle("sung", k <= wi));
        curWord = wi;
      }
    },
    timed,
  };
}
