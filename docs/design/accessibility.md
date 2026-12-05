# Accessibility: WCAG 2.2 AA

The design audit (`audit.md`, X4 and N2) ran axe over every page. This page records what is fixed, what pins it, and
what is still open. Bead: `karaoke-frontend.18`.

## Fixed, and what keeps it fixed

| Finding | WCAG | Fix | Test |
|---|---|---|---|
| The player's unsung lyric lines at 3.68:1 on the lyric panel | 1.4.3 | `--lyric-unsung` is `#8592ad`: 4.72:1 on `--surface-2`, 5.6:1 on `--bg` | `tests/test_design_system.py`: every dark-theme text token on its ground at 4.5:1 or more |
| Two empty column headers on Your music | 1.3.1 | They read Cover and Look up | `tests/test_accessibility.py`: no page has an empty `<th>` |
| Checkboxes at 20x13 px (Your music) and 13x13 px (Fair rotation) | 2.5.8 | `ui.css` sizes every checkbox and radio to `--target` (24 px) | `tests/test_accessibility.py` |
| The queue's arrows and remove buttons at about 32x22 px | 2.5.8 | At least `--target` each way | `tests/test_accessibility.py` |
| The melody legend and roll told note, suspect, selected and vocal apart by colour | 1.4.1 | A suspect is outlined in dashes, the selection in a solid ink line, the vocal is dots; the legend draws the same | `tests/test_accessibility.py`, `frontend/tests/melody-page.test.ts` |

Already in place before this bead: a visible focus ring on everything (`:focus-visible` in `ui.css`), the motion tokens
turned off under reduced motion (`tokens.css`, `player.css`), a `main` landmark on the TV page, and judgements and
ratings that are written as words as well as coloured.

## Still open

Each has its own bead, because the pages involved were being changed by other work at the time.

- The phone page: the Start microphone button's contrast, and no `main` landmark (`karaoke-frontend-a11y-phone`).
- axe in the end-to-end run, so a regression fails the check (`karaoke-frontend-a11y-axe-e2e`).
- The player's lyrics: lines can be clicked but not reached by keyboard, and there are no lyric display options (size,
  contrast) (`karaoke-frontend-a11y-lyrics`).
- A manual keyboard and screen-reader pass of every page, recorded here, once the above are in.
