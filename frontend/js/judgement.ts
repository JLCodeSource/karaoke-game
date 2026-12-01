// Per-note judgements (pure: no DOM). Stub: filled in by the next commit.

import type { Grades } from "./score.js";

export type Judgement = "perfect" | "great" | "good" | "miss";

export interface JudgementOptions {
  tolerance: number;
  grades: Grades;
}

export function judgeNote(_result: { coverage: number; meanError: number | null }, _options: JudgementOptions): Judgement {
  return "miss";
}
