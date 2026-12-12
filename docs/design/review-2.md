# Design review 2: craft and polish across the unified app

The first audit (`audit.md`) fixed structure: navigation, a shared design system and accessibility. Since then the app
has become three surfaces (`one-app.md`): find and queue, one playing page with solo and party modes, and the phone.
This review looks at how well each surface is made, and at whether the three feel like one product. Bead:
`karaoke-frontend-design-review-2`.

Every finding has an id, a severity, the principle it breaks and the bead that carries the fix. The design-system
changes are given as values, so a bead can apply them to `frontend/css/tokens.css` without further design work.

## How it was done

- **The real app.** A compose stack of its own (the end-to-end overlay, its own project name and ports, taken down
  afterwards) with three invented songs put through the real pipeline, a host who is also an administrator, a signed-in
  player and guests. The pages were driven with Playwright in the pinned browser image. Nothing was stubbed.
- **Sizes:** phone 390x844 (touch), tablet 820x1180 (touch), desktop 1440x900 and TV 1920x1080. The party screen was
  also looked at in 1280x720 and held upright.
- **Pages:** `index` (both tabs, the folders panel, the processing queue, tonight's queue), `player` in solo and party
  mode (`tv.html` is its alias), `remote`, `phone`, `account`, `admin`, `music`, `add`, `melody`, `lyrics`, `lab`,
  `recordings`, `watch`, `welcome`, `components` and the 404 page.
- **Journeys:**
  - a fresh install, as a guest and as the host
  - signing in, and a wrong password
  - uploading a song and watching it process, and an upload that fails
  - a solo song from the library to the score, as a guest and signed in, on a desktop, a tablet and a phone
  - a party night: the TV, the host's remote and three phones; queueing from each phone; the first turn; a phone
    joining as the microphone; a take-over asked and refused; a second singer joining as a duet; the results; the next
    turn; a skip; the end of the night
  - dead ends: a song that does not exist, a phone link with no code and one that has expired, a page that is missing
- **Measurements:** sideways scroll, controls under 44 px on touch sizes and under 24 px elsewhere, every font size
  the pages compute, the body's line height, and the contrast of every text and control colour on every ground it is
  used on, in both themes. The stylesheets were counted for sizes, radii and durations written by hand.
- **Control states:** one button, one input and one navigation link captured at rest, hovered, pressed, focused and
  disabled.
- **The light theme** was switched on by hand on four pages, since no page offers it yet.
- **Script:** the capture script was a throwaway and is not kept, as in the first audit. Its job belongs to the
  screenshot checks of `karaoke-frontend.12`.
- **Severity:**
  - **High:** stops or misleads someone on a party night, or hides a page's purpose.
  - **Medium:** a clear loss of quality: it slows people down, or looks unfinished.
  - **Low:** polish.

### Principles referred to

| | |
|---|---|
| C1 | One purpose per screen: the core action is visible at once, advanced ones wait until asked for |
| C2 | Content first: while a song plays the interface steps back, and returns on demand |
| C3 | Typography: one modular scale, body line height about 1.5, a clear hierarchy |
| C4 | Colour with intent: one accent for the main action, semantic colours used the same way everywhere, AA contrast |
| C5 | Space and grid: one spacing rhythm, related things grouped by proximity and alignment |
| C6 | Controls: designed rest, hover, pressed, focus and disabled states; one primary per screen; 44 px touch targets; verbs as labels |
| C7 | Feedback: a visible response within 100 ms, progress that says what is happening, empty states and errors that say what to do next, undo over confirm |
| C8 | Motion with purpose: short, eased, never delaying an action, off under reduced motion |
| C9 | Moments of delight, kept subtle: the score, a judgement, a turn handing over, a partner joining |
| C10 | Consistency: things that look alike behave alike across the three surfaces and both themes |

## What works

Keep these as the pages change.

- **Nothing scrolls sideways** at any size, and no page logged an error of its own during the journeys.
- **The focus ring** is visible on every control, in one colour, with an offset.
- **The party screen while a song plays** is close to right: the singer's name is the largest thing on screen, the
  active lyric line is unmistakable, and the judgement and combo pops are lively without getting in the way.
- **The phone pages' bottom action** (Start microphone, Next) sits in the thumb's reach, clear of the home bar.
- **Add a song's stage list** says what is happening, how long it has taken and how long it usually takes.
- **Plain words** almost everywhere: "Nobody sings twice before everyone named has had a turn", "This link has expired.
  Scan the QR code on the player again."
- **Tokens for colour** hold: no page stylesheet writes a raw colour, and the tests keep it so.
- **The skip confirmation** on the remote ("Tap again to skip", in amber) prevents a costly mistake without a dialog.

## The design system

`tokens.css` gave the app one palette. It did not give it one type scale, one spacing rhythm, one set of control
states or one set of timings: the pages still write those by hand. The findings below are the evidence, and "Proposed
values" after them is what the tokens should become.

**D1. Type sizes are ad hoc.** Medium. C3.
- The stylesheets write 40 different font sizes by hand (110 declarations), and use a size token 11 times.
- The desktop pages compute 14 different sizes between 12 and 35 px. The party screen adds 20 `clamp()` expressions of
  its own.
- No stylesheet sets a line height for body text, so paragraphs run at the browser's default (`normal`, about 1.2).
- Page introductions are set as hints: 13.6 px, dim, several lines long (the library's is 60 words).
- Headings do not form a ladder: `h1` is 1.5rem on most pages, 1.3rem on one and letter-spaced capitals on the remote.
- **Fix:** the scale in "Proposed values", applied in `tokens.css` and `ui.css`, then page by page.
- Beads: `karaoke-frontend-ds-type-scale`, then `karaoke-frontend-ds-adopt-chrome`, `-adopt-play` and `-adopt-phone`.

**D2. There is no spacing rhythm and no layout grid.** Medium. C5.
- Page stylesheets write margins and gaps in raw pixels (20, 12, 10, 8, 6, 4, 3, 2) beside the spacing tokens.
- Rows of controls stack with no space between them: on the library the search row, the primary button and the two
  lookup buttons touch.
- Labels sit on a different baseline from their controls ("Search" above its box, "Sort" beside its box, checkboxes
  below the text line).
- Each page sets its own width: 420, 640, 720, 760, 900, 1000, 1100, 1200 and 1300 px.
- **Fix:** spacing rules and three layout primitives (a page column, a stack and a cluster) in `ui.css`.
- Bead: `karaoke-frontend-ds-spacing-layout`.

![Control states today](review-2/control-states.png)

**D3. Controls have a rest state and a focus state, and little else.** Medium. C6, C7.
- Hover changes only the border colour. Pressed changes nothing, so a click or tap gets no response until the page
  answers.
- A disabled primary button is the accent at half opacity: a muddy pink that reads as "almost active".
- Inputs have no hover state and no invalid state.
- "Selected" is drawn three ways: a blue underline (the library's tabs), a blue fill (Vocals, the stem mixer) and pink
  text on a raised ground (the header's current page). Hovering a header link gives it the current page's ground.
- Outside the phone and remote pages a control is 31 px tall. On a phone or tablet that covers the library, the
  account page, the admin page and the player's mix row: 21 to 29 controls under 44 px on each.
- **Fix:** the state table in "Proposed values", one height for pointer screens and one for touch.
- Bead: `karaoke-frontend-ds-control-states`. `karaoke-frontend-player-small-controls` keeps what is left over.

**D4. Colour roles are loose, and control edges are nearly invisible.** Medium. C4, WCAG 1.4.11.
- A control's border (`--line`) has 1.4:1 against the field and the surface, and a button's ground has 1.15:1 against
  the card it sits on. WCAG asks 3:1 for the edge of a control.
- Amber means "warning" in the tokens, but the player uses it for every status line and every hint, and Check the
  notes uses it for "0 of 40 notes look doubtful", which is good news.
- The score is green in solo mode and teal on the party screen.
- Blue is used for links, for "selected" and for the library's current tab; pink for the brand, the primary button,
  the singer's name and the sung lyric.
- **Fix:** a stronger line for control edges, named accent states, and one role per colour, in "Proposed values".
- Bead: `karaoke-frontend-ds-colour-roles`.

![The player with the light theme switched on by hand](review-2/light-play-desktop.png)

**D5. The light theme leaves 27 tokens dark.** Low today, because no page offers it. C4, C10.
- `[data-theme="light"]` redefines the base palette and none of the player's tokens. Unsung lyrics come out at 2.65:1,
  the score at 1.63:1, "Perfect" at 1.41:1.
- **Fix:** light values for every token, in the contrast tables below. The test that checks contrast runs over both
  themes.
- Beads: `karaoke-frontend-ds-colour-roles` adds the values, `karaoke-frontend-light-theme` switches the theme on.

**D6. Timings are written by hand, and nothing answers a press.** Low. C8.
- Five durations (0.15, 0.2, 0.25 s) are written in `player.css`; the two motion tokens are used twice.
- Reduced motion is honoured, but by a second list of selectors in `player.css` that must be kept in step by hand.
- **Fix:** four duration tokens and three easings, used everywhere, so reduced motion is one rule.
- Bead: `karaoke-frontend-ds-motion`.

**D7. Messages stay on screen after they stop being true.** Medium. C7.
- "Added Paper Lanterns for Ann" stays on the remote for the rest of the night, above the queue.
- Each page has its own status line, in its own colour, in its own place.
- The toast in `ui.css` is used by no page.
- **Fix:** good news is a toast that leaves after 4 s; trouble is an inline message beside the control that failed, and
  stays until it is fixed.
- Bead: `karaoke-frontend-feedback-components` (updated with the values).

**D8. The product has four names, and a song is written three ways.** Low. C10.
- The header says "Karaoke"; the pages are titled "Karaoke", "Karaoke Player", "Karaoke remote", "Karaoke night" and
  "Phone microphone". The product is Karaoke Knight.
- The library writes "Artist - Title", the remote's search and the party screen write "Title - Artist", and the queue
  writes "Singer - Title". All use a hyphen with spaces, so a duet's "Dee & Eli - Harbour Lights" reads as a band.
- The phone page calls the party screen "the player"; the remote calls it "the TV".
- **Fix:** one name, one way to write a song (title first, artist second, in a dimmer weight), and "the TV" for the
  party screen.
- Bead: `karaoke-frontend-ds-names-labels`.

**D9. The header's right-hand side is unfinished.** Low. C5.
- The "Admin" badge touches the "Manage accounts" link.
- On a phone the signed-in line wraps under the navigation and is right-aligned on its own.
- "Play" opens the party screen, which asks for a press to "Start the night". Someone alone at a laptop wanted a song.
- **Fix:** a gap token between the header's parts, the signed-in name as a link to the account page, and "Play" renamed
  "Party" (solo singing starts from a song in the library).
- Bead: `karaoke-frontend-header-polish`.

### Proposed values

These go into `tokens.css` and `ui.css`. Names that exist keep their names.

#### Type: one scale, ratio 1.25

| Token | rem | At 16 px | Use |
|---|---|---|---|
| `--text-sm` | 0.8 | 12.8 | captions, badges, table headings, field labels |
| `--text-md` | 1 | 16 | body, controls, page introductions |
| `--text-lg` | 1.25 | 20 | card titles, big buttons, unsung lyric lines |
| `--text-xl` | 1.563 | 25 | section headings (`h2`), page headings on a phone |
| `--text-2xl` | 1.953 | 31 | page headings (`h1`), the active lyric line |
| `--text-3xl` | 2.441 | 39 | the running score, a judgement pop |
| `--text-4xl` | 3.052 | 49 | the final score in solo mode |
| `--text-5xl` | 3.815 | 61 | the singer's name on the party screen |
| `--text-6xl` | 4.768 | 76 | the score on the party screen |

- `--text-xs` goes. Its uses move to `--text-sm`: there is one small size, and nothing a sentence long uses it.
- **Line height:** `--leading-tight: 1.1` (2xl and up), `--leading-snug: 1.3` (headings, lists, buttons),
  `--leading-body: 1.5` (set on `body`).
- **Weight:** `--weight-regular: 400`, `--weight-strong: 600`, `--weight-display: 800`. No other weights.
- **Capitals labels** (`.heading`): `--text-sm`, `--weight-strong`, `letter-spacing: .12em` as `--tracking-caps`. Today
  the pages use .18em, .2em and .25em.
- **Typefaces:** `--font` and `--mono` stay. Numbers that change (time, score) use `font-variant-numeric: tabular-nums`.
- **The party screen uses the same tokens on a larger root.** In party mode the root font size is
  `clamp(16px, 2.6vh, 56px)`: 18.7 px on a 720p screen, 28 px on 1080p, 56 px on 2160p. Body text is then 28 px on a
  1080p TV, which is the 10-foot minimum, and the 20 `clamp()` expressions in `tv.css` become tokens.

#### Space: a 4 px base

| Token | rem | px |
|---|---|---|
| `--space-1` | 0.25 | 4 |
| `--space-2` | 0.5 | 8 |
| `--space-3` | 0.75 | 12 |
| `--space-4` | 1 | 16 |
| `--space-5` | 1.5 | 24 |
| `--space-6` | 2 | 32 |
| `--space-7` (new) | 3 | 48 |
| `--space-8` (new) | 4 | 64 |

- **Rhythm:** `--space-2` between a label and its control, and inside a group of controls. `--space-3` between controls
  in a row. `--space-4` between rows, and as a card's padding on a phone. `--space-5` as a card's padding elsewhere and
  between a heading and what follows. `--space-6` between sections. `--space-7` above a page's first heading on a
  desktop.
- **Page gutter** `--gutter`: `--space-4` under 640 px wide, `--space-5` from 640 px, `--space-6` from 1024 px.
- **Page widths:** `--measure-form: 26rem` (sign in, one-column forms), `--measure-read: 45rem` (account, admin,
  welcome, add, lab, recordings), `--measure-wide: 80rem` (library, playing page, notes and lyrics editors).
- **Layout primitives in `ui.css`:** `.page` (centred column: `max-width` from a measure, `padding: var(--gutter)`),
  `.stack` (children spaced by `--space-4`; `.stack-tight` by `--space-2`), `.cluster` (a wrapping row, `gap:
  var(--space-3)`, centred on the cross axis).
- **Control height:** `--control: 2.5rem` (40 px) with a pointer. Under `@media (pointer: coarse)` every button, input
  and select is at least `--tap` (48 px) tall.
- **Radius:** `--radius-sm: .25rem`, `--radius-md: .5rem` (from .45), `--radius-lg: 1rem`, `--radius-pill`. The 16 raw
  radii in the page stylesheets map to these.

#### Colour: roles

| Role | Token | Used for |
|---|---|---|
| Brand and the main action | `--accent` | the primary button, the product name, the singer's name, the sung lyric |
| Live and information | `--cool` | focus rings, "connected", the running and final score, progress |
| Links | `--link` | links, and nothing else |
| Selected | `--accent-soft` ground, `--accent` edge | a chosen tab, a pressed toggle, the current page |
| Success | `--ok` | saved, done, a good rating |
| Warning | `--warn` | something needs attention; never plain status |
| Danger | `--danger` | errors and destructive actions |
| Neutral text | `--ink`, `--dim` | everything else, including status lines and hints |

**The brand palette (`karaoke-brand-identity`).** The Karaoke Knight logo is drawn in three of these roles and
nothing else: the helm is `--accent`, the plume is `--cool` and the name is `--ink`, on `--bg`. The maintainer chose
**royal violet** for the accent, in place of the pink this review found. `docs/design/brand.md` has the logo's files
and rules, and shows the three directions considered (brass, steel blue, royal violet).

| Brand colour | Role | Dark | Light |
|---|---|---|---|
| Violet | `--accent`: the helm, "Knight" in the wordmark, the main action | `#b79bff` | `#6a3fd0` |
| Violet, hovered | `--accent-hover` | `#cdb9ff` | `#5932b3` |
| Violet, pressed | `--accent-pressed` | `#9b7df2` | `#492894` |
| Violet, soft | `--accent-soft`: the ground of anything selected | `#2b2254` | `#ede6fd` |
| Text on violet | `--accent-ink` | `#140b2e` | `#ffffff` |
| Plume | `--cool`: the plume, and what is live | `#5eead4` | `#0f766e` |
| Night | `--bg`: the ground of the icons and the party screen | `#0b1020` | `#f6f5fb` |
| Steel | `--ink`: "Karaoke" in the wordmark | `#f4f1ff` | `#191530` |

What follows from a violet accent:

- **No token is pink or magenta** in either theme (`test_no_token_is_pink_or_magenta`).
- **The sung lyric and a selected note take the accent**: `--sung` and `--note-selected` are `var(--accent)` in each
  theme, where they were pinks of their own.
- **A note waiting on the roll is a slate, not an indigo**: `--note` is `#8f9cc2` (dark) and `#475a8a` (light). An
  indigo note beside a violet "sung" note could not be told apart (1.3:1, and 23 degrees of hue).
- The dark theme's violet is not for light grounds (2.12:1 on the light `--bg`): a light ground takes the light
  theme's values, which is why the logo has an `-on-light` version.
- `karaoke-brand-identity` set `--accent`, `--accent-ink`, `--sung`, `--note-selected` and the dark `--note` in
  `tokens.css`. `karaoke-frontend-ds-colour-roles` adds the hover, pressed and soft tokens and the light theme's
  other values. `tests/test_brand.py` keeps the logo's colours equal to the tokens.

New and changed tokens:

| Token | Dark | Light | Why |
|---|---|---|---|
| `--line-strong` (new) | `#6b76a8` | `#7f84aa` | the edge of a button, input or select: 3:1 or more on its ground |
| `--accent-hover` (new) | `#cdb9ff` | `#5932b3` | the primary button hovered |
| `--accent-pressed` (new) | `#9b7df2` | `#492894` | the primary button pressed |
| `--accent-soft` (new) | `#2b2254` | `#ede6fd` | the ground of anything selected |
| `--accent`, `--accent-ink` | `#b79bff`, `#140b2e` | `#6a3fd0`, `#ffffff` | the brand's violet, in place of the pink (done) |
| `--score` | `var(--cool)` | `var(--cool)` | one colour for the score in both modes |
| `--pressed`, `--pressed-line` | removed | removed | replaced by `--accent-soft` and `--accent` |
| `--ok` | unchanged | `#166534` | 4.24:1 on `--surface-2` today |
| `--warn-soft` | unchanged | `#8a5300` | 4.17:1 on `--surface-2` today |
| `--lyric-unsung` | unchanged | `#5f6485` | not set in the light theme today |
| `--sung` | `var(--accent)` | `var(--accent)` | the sung lyric is the accent's role (done) |
| `--judge-perfect`, `--rate-ok` | unchanged | `#92400e`, `#854d0e` | not set today |
| `--judge-great`, `--rate-perfect` | unchanged | `#047857` | not set today |
| `--judge-good` | unchanged | `#1d4ed8` | not set today |
| `--judge-miss`, `--rate-missed` | unchanged | `#55597a` | not set today |
| `--rate-great` | unchanged | `#3f6212` | not set today |
| `--loop-bg`, `--weak-bg` | unchanged | `#dbe4f0`, `#fdf0d5` | not set today |
| `--note` | `#8f9cc2` (done) | `#475a8a` | a slate, told from the violet accent; the light value is not set today |
| `--note-vocal` | unchanged | `#0369a1` | not set today |
| `--note-suspect` | unchanged | `#b45309` | not set today |
| `--note-selected` | `var(--accent)` | `var(--accent)` | a selected note is the accent's role (done) |
| `--scene-far`, `--scene-near` | unchanged | `#dcdbec`, `#cfcee4` | not set today |
| `--scene-star-far`, `--scene-star-near` | unchanged | `#c2c1da`, `#b3b2cf` | not set today |
| `--overlay`, `--overlay-strong` | unchanged | `#f6f5fbcc`, `#f6f5fbe6` | not set today |
| `--shadow-hard` | unchanged | `#191530` | not set today |

#### Contrast: the dark theme

Each figure is the WCAG contrast of the text or mark on that ground. Text needs 4.5:1; large text and the edges of
controls need 3:1. **Bold** fails.

| Foreground | `--bg` | `--bg-deep` | `--surface` | `--surface-2` | `--field` |
|---|---|---|---|---|---|
| `--ink` `#f4f1ff` | 17.01 | 17.87 | 15.26 | 13.28 | 16.25 |
| `--dim` `#9aa3c7` | 7.61 | 7.99 | 6.82 | 5.94 | 7.26 |
| `--link` `#90cdf4` | 11.02 | 11.57 | 9.89 | 8.60 | 10.53 |
| `--accent` `#b79bff` | 8.25 | 8.66 | 7.40 | 6.44 | 7.87 |
| `--cool` `#5eead4` | 12.80 | 13.44 | 11.48 | 9.99 | 12.22 |
| `--warn` `#fbbf24` | 11.34 | 11.91 | 10.17 | 8.85 | 10.83 |
| `--warn-soft` `#fcd34d` | 13.13 | 13.79 | 11.78 | 10.25 | 12.54 |
| `--danger` `#fc8181` | 7.75 | 8.14 | 6.95 | 6.05 | 7.40 |
| `--ok` `#68d391` | 10.20 | 10.71 | 9.15 | 7.96 | 9.74 |
| `--lyric-unsung` `#8592ad` | 6.05 | 6.35 | 5.43 | 4.72 | 5.78 |
| `--sung` (the accent) `#b79bff` | 8.25 | 8.66 | 7.40 | 6.44 | 7.87 |
| `--judge-perfect`, `--warn` `#fbbf24` | 11.34 | 11.91 | 10.17 | 8.85 | 10.83 |
| `--judge-great`, `--rate-perfect` `#34d399` | 9.85 | 10.34 | 8.83 | 7.69 | 9.41 |
| `--judge-good` `#60a5fa` | 7.45 | 7.82 | 6.68 | 5.81 | 7.11 |
| `--judge-miss` `#94a3b8` | 7.38 | 7.75 | 6.62 | 5.76 | 7.05 |
| `--rate-great` `#a3e635` | 12.56 | 13.19 | 11.26 | 9.80 | 11.99 |
| `--rate-ok` `#facc15` | 12.36 | 12.98 | 11.09 | 9.65 | 11.81 |
| `--rate-missed` `#9ca3af` | 7.46 | 7.83 | 6.69 | 5.82 | 7.12 |
| `--line` `#2a3258` (a control's edge today) | **1.53** | **1.61** | **1.37** | **1.19** | **1.46** |
| `--line-strong` `#6b76a8` (proposed) | 4.31 | 4.53 | 3.87 | 3.37 | 4.12 |

| Pair | Ratio |
|---|---|
| `--accent-ink` on `--accent` (the primary button) | 8.19 |
| `--accent-ink` on `--accent-hover` (final) | 10.72 |
| `--accent-ink` on `--accent-pressed` (final) | 5.92 |
| `--ink` on `--accent-soft` (final, selected) | 12.93 |
| `--accent` on `--accent-soft` (final, selected edge and label) | 6.27 |
| `--ink` on `--surface-3` (a button hovered) | 8.70 |
| `--dim` on `--surface-3` | **3.89**: never put dim text on `--surface-3` |
| `--on-strong` on `--danger-strong` (the recording badge) | 6.47 |
| `--bg-deep` on `--ok` (the phone's "Connected" line) | 10.71 |
| `--accent-ink` on `--warn` ("Tap again to skip") | 11.26 |
| `--warn` on `--weak-bg` ("work on this") | 7.81 |
| `--ink` on `--loop-bg` (a looped lyric line) | 9.87 |
| `--note` on `--bg-deep`, on `--scene-star-near` (notes on the roll) | 7.29, 3.38 |
| `--focus` on `--bg`, on `--surface` | 12.80, 11.48 |
| `--accent-hover` on `--bg`, `--surface`, `--surface-2` (final) | 10.80, 9.69, 8.43 |
| `--accent-pressed` on `--bg`, `--surface`, `--surface-2` | 5.96, 5.35, 4.65 |
| The logo: helm `--accent`, plume `--cool`, name `--ink` on `--bg` (a mark needs 3:1) | 8.25, 12.80, 17.01 |
| The logo on `--bg-deep`, the party screen's ground: helm, plume, name | 8.66, 13.44, 17.87 |
| The header's mark: `--accent` on `--surface` | 7.40 |
| `--cool` on `--accent-soft` | 9.73 |

The dark theme's text passes everywhere it is used. Its one failure is the edge of controls.

#### Contrast: the light theme, with the proposed values

| Foreground | `--bg` `#f6f5fb` | `--bg-deep` `#e4e3f0` | `--surface` `#ffffff` | `--surface-2` `#ecebf5` |
|---|---|---|---|---|
| `--ink` `#191530` | 16.26 | 13.89 | 17.63 | 14.92 |
| `--dim` `#55597a` | 6.26 | 5.34 | 6.78 | 5.74 |
| `--link` `#1d4ed8` | 6.18 | 5.28 | 6.70 | 5.67 |
| `--accent` `#6a3fd0` | 5.99 | 5.11 | 6.49 | 5.49 |
| `--cool` `#0f766e` | 5.05 | 4.31 (large text only) | 5.47 | 4.63 |
| `--warn` `#92400e` | 6.54 | 5.59 | 7.09 | 6.00 |
| `--warn-soft` `#8a5300` (was `#a16207`: 4.17 on `--surface-2`) | 5.84 | 4.99 | 6.33 | 5.36 |
| `--danger` `#b91c1c` | 5.97 | 5.10 | 6.47 | 5.47 |
| `--ok` `#166534` (was `#15803d`: 4.24 on `--surface-2`) | 6.58 | 5.62 | 7.13 | 6.03 |
| `--lyric-unsung` `#5f6485` (was 2.65) | 5.31 | 4.54 | 5.76 | 4.87 |
| `--sung` (the accent) `#6a3fd0` (was 2.24) | 5.99 | 5.11 | 6.49 | 5.49 |
| `--judge-perfect` `#92400e` (was 1.41) | 6.54 | 5.59 | 7.09 | 6.00 |
| `--judge-great`, `--rate-perfect` `#047857` (was 1.63) | 5.06 | 4.32 (large text only) | 5.48 | 4.64 |
| `--judge-good` `#1d4ed8` (was 2.15) | 6.18 | 5.28 | 6.70 | 5.67 |
| `--judge-miss`, `--rate-missed` `#55597a` (was 2.17) | 6.26 | 5.34 | 6.78 | 5.74 |
| `--rate-great` `#3f6212` (was 1.28) | 6.53 | 5.58 | 7.08 | 5.99 |
| `--rate-ok` `#854d0e` (was 1.30) | 6.32 | 5.40 | 6.85 | 5.80 |
| `--note` `#475a8a` | 6.25 | 5.34 | 6.78 | 5.74 |
| `--note-vocal` `#0369a1` | 5.47 | 4.67 | 5.93 | 5.02 |
| `--note-suspect` `#b45309` (a mark, 3:1) | 4.63 | 3.96 | 5.02 | 4.25 |
| `--line-strong` `#7f84aa` (a control's edge, 3:1) | 3.35 | 2.86: no controls straight on `--bg-deep` | 3.63 | 3.07 |

| Pair | Ratio |
|---|---|
| `--accent-ink` `#ffffff` on `--accent`, `--accent-hover`, `--accent-pressed` | 6.49, 8.29, 10.42 |
| `--ink` on `--accent-soft` `#ede6fd`; `--accent` on it | 14.55, 5.36 |
| `--ink` on `--loop-bg` `#dbe4f0`, on `--weak-bg` `#fdf0d5` | 13.74, 15.61 |
| `--warn` on `--weak-bg` | 6.28 |
| `--on-strong` on `--danger-strong` | 6.47 |
| `--note` on `--scene-near`, on `--scene-star-near` | 4.39, 3.29 |
| `--accent-hover`, `--accent-pressed` on `--bg`, `--surface`, `--surface-2` | 7.65, 8.29, 7.02; 9.62, 10.42, 8.82 |
| `--cool` on `--accent-soft` | 4.52 |
| The logo on light: helm `--accent`, plume `--cool`, name `--ink` on `--bg`; on `--surface` | 5.99, 5.05, 16.26; 6.49, 5.47, 17.63 |
| The dark theme's violet `#b79bff` on the light `--bg` | **2.12**: use the `-on-light` logo |

#### Control states

| State | Button (`.btn`) | Primary (`.btn-primary`) | Input, select |
|---|---|---|---|
| Rest | ground `--surface-2`, edge `--line-strong`, text `--ink` | ground `--accent`, text `--accent-ink`, weight 600 | ground `--field`, edge `--line-strong` |
| Hover | ground `--surface-3`, edge `--dim` | ground `--accent-hover` | edge `--dim` |
| Pressed | ground `--surface`, `transform: translateY(1px) scale(.98)` | ground `--accent-pressed`, same transform | as focus |
| Focus (keyboard) | `outline: 2px solid var(--focus)`, offset 2 px (as today) | the same | edge `--focus`, and the same outline |
| Selected (`aria-pressed`, `aria-selected`, `aria-current`) | ground `--accent-soft`, edge `--accent`, text `--ink`, weight 600 | not used | not used |
| Disabled | ground transparent, edge `--line`, text `--dim`, `cursor: not-allowed`, no hover | the same as a disabled button: never a faded accent | the same, with `opacity: .6` on the value |
| Invalid | not used | not used | edge `--danger`, and a message in `--danger` under it, tied by `aria-describedby` |

- Hover and pressed take `--fast`. Under `@media (hover: none)` there is no hover state, so a tap does not leave one
  behind.
- A danger button (`.btn-danger`) is a button with a `--danger` edge and text; hovered, its ground is `--danger` and
  its text `--bg-deep`.
- One primary button per screen stays the rule (`tests/test_design_system.py`). A second strong action is a plain
  button; a third goes behind "More".
- Labels are verbs that say what happens: "Sing", "Queue", "Start the night", "Keep my turn". Not "No", "OK" or a bare
  arrow without a label.

#### Motion

| Token | Value | Use |
|---|---|---|
| `--fast` | 0.12s (from 0.15s) | hover, press, a toggle changing |
| `--slow` | 0.24s (from 0.3s) | something appearing or leaving: a toast, a drawer, a tab's panel, the active lyric line |
| `--page` (new) | 0.4s | a screen changing: the results arriving, the hand-over between turns, a dialog |
| `--reveal` (new) | 0.9s | the score counting up, once, at the end of a song |
| `--ease` | `cubic-bezier(.2, .7, .2, 1)` (as today) | anything arriving or moving |
| `--ease-in` (new) | `cubic-bezier(.4, 0, 1, 1)` | anything leaving |
| `--ease-pop` (new) | `cubic-bezier(.34, 1.56, .64, 1)` | a judgement, a combo, a partner joining: a small overshoot |

- Nothing waits for an animation: a control acts on press, and the animation follows.
- Things leave the way they came.
- Under `prefers-reduced-motion: reduce` all four durations are `0s`, in `tokens.css` alone. A page never writes a
  duration by hand, so no page needs its own reduced-motion rule.

## Find and queue (`index.html`)

![The library as a guest sees it on a phone](review-2/library-guest-phone.png)

**L1. The page's purpose is below the host's tools.** High. C1.
- A guest on a phone meets, in order: a 60-word introduction about folders and processing, a Music folders
  disclosure, search, sort, three filters (two of them, "Has pitch" and "Name unknown", are about files), a disabled
  pink "Add selected to the game", two tabs, a count, a table heading, and then the first song, at about two thirds of
  the way down the first screen.
- The page's one primary button is the host's import action. It is disabled for everyone until files are ticked on the
  other tab.
- Hosts get two more rows of lookup buttons between the search and the songs.
- **Fix:** search and the songs come first. Everything a host manages moves into one "Manage the library" disclosure,
  shown to hosts only, below the list. The primary action on this page is a song's own "Sing".
- Bead: `karaoke-frontend-library-sing-first`.

![The library as the host sees it on a desktop](review-2/library-host-desktop.png) ![The library on a tablet](review-2/library-host-tablet.png)

**L2. A song is a table row, and its main action is the weakest thing in it.** Medium. C1, C5, C6.
- "Sing now" is a text link; "Add to queue" beside it is a button.
- "Lyrics" and "Pitch" in green are two columns that say "yes" on every ready song.
- The cover column is empty when a song has no cover: no placeholder.
- On a phone the five columns squeeze the title to three or four words a line, and the row grows to 115 px.
- The artist comes first and in the same weight as the title.
- **Fix:** a list of song rows, not a table: cover (or a placeholder tile), title over artist, difficulty, then "Sing"
  and "Queue". What is missing (no lyrics, no notes) shows as a badge, and only then.
- Bead: `karaoke-frontend-library-song-rows`.

![An empty library](review-2/library-empty-desktop.png)

**L3. Empty states are a count and a table heading.** Medium. C7.
- An empty library shows "0 songs" over "Cover Song Lyrics Pitch State". So does an empty folder tab and a search with
  no matches.
- **Fix:** each empty state says why it is empty and offers the next step.
- Bead: `karaoke-frontend-library-empty-states`.

![Songs being processed](review-2/library-processing-desktop.png)

**L4. The processing queue is three lines of text.** Medium. C7.
- "being prepared" and "waiting in line" with no stage, no time and nothing moving, for a job that takes minutes.
- Add a song already shows the stages, the time so far and the usual time for the same job.
- **Fix:** the same stage progress on each queue row, and a toast when a song becomes ready.
- Bead: `karaoke-frontend-library-processing`.

![Tonight's queue beside the library](review-2/library-tonight-desktop.png)

**L5. Tonight's queue is unstyled.** Medium. C5, C6.
- The panel is a bare disclosure: no card, no heading style.
- Each turn's three buttons wrap, so the remove button of the fourth turn sits alone on its own line.
- "Start the first turn" is offered to guests, and "Fair rotation" is shown to everyone with no explanation here.
- The turn being sung is told apart only by link-blue text.
- **Fix:** a card with the turn being sung on top, turns as two-line rows with their buttons in a fixed column, host
  controls for hosts only.
- Bead: `karaoke-frontend-library-tonight`.

**L6. Two pages manage the same files.** Low. C1, C10.
- The library's second tab and `music.html` both list the folder's files, with different columns, different lookup
  buttons ("Find lyrics online", "Find what's missing", "Find all missing", "Find missing") and different import
  buttons ("Add selected to the game", "Import selected").
- **Fix:** one place. This needs the maintainer's choice: see the bead.
- Bead: `karaoke-frontend-library-one-manage-place`.

## The playing page, solo (`player.html`)

![A song loaded on a phone](review-2/play-loaded-phone.png)

**P1. On a phone the fixed bar covers the page.** High. C1, C6.
- The bar holds Play, the microphone, Use phone, two 5-second jumps, Restart and the time, in three rows: about 205 px
  of an 844 px screen.
- The page leaves 112 px of room for it, so the last 90 px of the page can never be seen or pressed. The Timing and
  More drawers sit there: the capture script could not click them.
- At the end of a song the bar covers the middle of the results.
- **Fix:** one row: Play, the microphone and the time. The rest moves into the page. The page's bottom padding is
  measured from the bar.
- Bead: `karaoke-frontend-play-phone-transport`.

**P2. A guest's score is interrupted by a browser dialog.** High. C7, C9.
- When a guest's song ends, the browser's own `prompt()` asks "Keep this score under a name (cancel to skip):" before
  the results can be read. It is unstyled and blocks the page.
- The page already has a "Singer" name field, further down.
- **Fix:** the name is asked in the results card, with a "Save my score" button, and nothing blocks.
- Bead: `karaoke-frontend-play-guest-name`.

![The results on a desktop](review-2/play-results-desktop.png) ![The results on a phone](review-2/play-results-phone.png)

**P3. The results are below the controls, and say the same thing three times.** Medium. C1, C3, C6.
- The results card appears under two rows of controls, two drawers and the singer line. On a desktop it starts at the
  fold.
- The score is shown twice (the running score still shows above the card).
- Three lines summarise the same song in two vocabularies: "Perfect 21 · Great 2 · Good 0 · Miss 1", "Best combo 13 ·
  Combo score 4520" and "21 perfect, 2 good, 0 ok, 1 missed - longest streak 13 - your best yet: …".
- "Sing again" is a plain button, and there is no way on to another song.
- A guest's board reads "1. Singer 93".
- On a phone each lyric line in the breakdown wraps to one word a line.
- **Fix:** the results take the stage's place. One score, one rating word, one tally line, "Sing again" as the primary
  button and "Choose another song" beside it. The line-by-line breakdown opens on request.
- Bead: `karaoke-frontend-play-results`.

![Singing on a desktop](review-2/play-singing-desktop.png)

**P4. While a song plays, the page does not step back.** Medium. C2.
- The site header, the heading with its three links, the mix row, Background and Speed, the practice hint, the Singer
  field and "Latency 0 ms" all stay.
- The note roll keeps its 260 px while the screen has room for twice that.
- **Fix:** while singing, only the stage, the lyrics, the score and one row of controls remain; the stage grows. A
  pause, a key or a pointer movement brings the rest back.
- Bead: `karaoke-frontend-play-singing-recedes`.

![A song loaded on a desktop](review-2/play-loaded-desktop.png)

**P5. The heading is "Karaoke Player", and the song is its small print.** Medium. C3, C5.
- The song's title and artist are 16 px dim text inside the `h1`. Three links in the same `h1` are the largest text on
  the page. "Sign in" floats under them, repeating the header.
- A song that does not exist leaves "Song not found." in amber and nothing else.
- **Fix:** the song's title is the heading, with its artist and cover. The song's tools (Check the notes, Compare
  separations) become a small menu. "Song not found" offers the library.
- Bead: `karaoke-frontend-play-song-heading` (takes in `karaoke-frontend-player-account-corner`).

**P6. The controls under the song are one long sentence.** Low. C5, C6.
- Music volume, a Vocals button, an unlabelled second slider, Key with five parts, Background and Speed run together
  with one gap between all of them.
- "Microphone on" is drawn as a disabled button, so being live looks like being switched off.
- "Latency 0 ms" is a developer's figure.
- **Fix:** three labelled groups (Sound, Key, Speed), the microphone as a toggle that shows it is live, the rest in
  More.
- Bead: `karaoke-frontend-play-controls-groups`.

**P7. The score arrives without ceremony.** Low. C9.
- In both modes the final score replaces the running score in place. Nothing marks the moment.
- **Fix:** the score counts up over `--reveal`, the rating word pops, and a personal best gets its line. All still
  under reduced motion.
- Bead: `karaoke-frontend-play-score-reveal`.

## The playing page, party mode (`player.html?mode=party`)

![The next turn begins](review-2/party-next-turn-tv.png)

**T1. One turn ends and the next begins with no hand-over.** High. C7, C8, C9.
- After the results the heading changes to the next singer and song while the stage still shows the last song's
  lyrics and the edge of its results.
- Nothing tells the next singer to get ready, or how to connect a phone.

![A turn starts with no microphone](review-2/party-singing-no-phone-tv.png)

- When a turn starts and no phone is connected, the song plays and the TV says nothing about a microphone. The way in
  is "Add a mic" on the singer's remote, which the TV never mentions.
- **Fix:** a hand-over screen between turns: who is next, what they sing, and how to pick up the microphone. The song
  starts when their phone connects, or after a countdown.
- Bead: `karaoke-frontend-tv-turn-transitions` (rewritten, raised to P1).

![The TV with a queue, before the first turn](review-2/party-idle-queued-tv.png)

**T2. The TV asks for a mouse, and stops showing how to join.** High. C1, C2, 10-foot use.
- The sidebar always carries a select box and a "Reset position" button for the singer's video, and a select box and
  "Show a code" for a singer's phone. Before the first song those buttons are 11 px high text.
- "Solo mode" is a link in the corner, 11 px before the night starts.
- Once one remote has connected, the code to connect a remote is gone. The fourth guest to arrive has nothing to scan.
- **Fix:** the sidebar holds the score, who is next and a small join code that never leaves. The pointer controls move
  to a host panel that opens on a key or a pointer movement.
- Bead: `karaoke-frontend-party-join-always`. Choosing the video from the phone stays with
  `karaoke-frontend-tv-video-on-remote`.

![The results on the TV](review-2/party-results-tv.png)

**T3. The results on the TV are a list over a ghost of the song.** Medium. C2, C3, C9.
- The night's ranking is drawn over the stage through a translucent layer: the last lyric lines show through it.
- The heading still says "Now singing".
- The singer's final score, the point of the moment, is in the sidebar; the centre of the screen is the ranking.
- **Fix:** an opaque results screen in two beats: the singer's score and rating, large and centred, then the night's
  ranking.
- Bead: `karaoke-frontend-party-results`.

![The start of the night](review-2/party-start-tv.png)

**T4. The start, idle and end screens are unfinished.** Medium. C1, C5, C7.
- The start screen's sidebar shows through its cover, and its one sentence is about the browser.
- With four turns queued, the idle screen still says "Nobody is singing yet". It should say who is first and that the
  remote starts the night.
- Before anyone queues, "Up next" is an empty card.
- When the night ends, "Nobody is singing yet" shows faintly through the ranking.

![The end of the night](review-2/party-night-over-tv.png)

- Long names wrap the heading, "Solo mode" drops to a second line, and the whole stage moves down 50 px between one
  turn and the next.
- **Fix:** three designed states and a heading with fixed places.
- Bead: `karaoke-frontend-party-states`.

![The party screen at 1280x720](review-2/party-singing-720p.png) ![The party screen held upright](review-2/party-singing-tablet.png)

**T5. The stage does not fit the screen it is on.** Medium. C5.
- On a 1080p screen there is an empty band under the lyrics; on a 720p screen the lyric line after next is cut in
  half.
- Held upright (a tablet as the party screen) the sidebar keeps its width and the stage gets a third of the screen.
- **Fix:** the stage fills its area at every size: the roll takes the spare height, the lyrics always show whole lines,
  and a narrow or upright screen puts the sidebar under the stage.
- Bead: `karaoke-frontend-party-stage-fit`.

## The phone (`remote.html` and `phone.html`)

![A guest's remote while someone else sings](review-2/remote-guest-turn-phone.png)

**R1. Every phone's main button is the host's skip.** High. C1, C6.
- The fixed pink button at the bottom of the remote reads "Skip to the next turn" (or "Start the first turn", or
  "Finish this turn") on every phone: the host's, a guest's, and the phone of the person singing.
- It works on every phone: any guest can end anyone's turn with two taps, and the singer has it under their thumb all
  through their song.
- It covers the lower part of the song list.
- **Fix:** the bottom action follows the phone's role and the moment: a host gets Next, the singer whose turn it is
  gets "Start microphone", everyone else gets "Add a song". Whether a guest may skip at all is the maintainer's call
  (see the bead).
- Bead: `karaoke-frontend-phone-action-by-role`.

**R2. The phone is still two pages.** High. C1, C10.
- The remote and the microphone are separate pages with separate looks: capitals headings and cards on one, centred
  text and a large heading on the other.
- "Add a mic" on the remote opens the microphone page, which has no way back; its "Disconnect" lands on the desktop
  library.
- **Fix:** one page, as `one-app.md` says. This is already `karaoke-phone-unified` (P1). The beads for R1, R3, R4 and
  R5 are written so that each improves today's pages and carries over to the one page.
- Bead: `karaoke-phone-unified` (noted there).

![The microphone page, connected](review-2/phone-connected-phone.png)

**R3. The connected microphone page is ten centred controls of equal weight.** Medium. C1, C5, C6.
- Turn camera on, Use back camera (offered while the camera is off), "Another singer is already on?" with two join
  buttons (offered when nobody else is singing), a green bar with no label, a microphone picker, a hint, Stop,
  Disconnect.
- The fixed Stop bar covers the microphone hint and the amber warning that the screen may sleep.
- The heading "Use this phone as the microphone" takes a fifth of the screen after it has stopped being news.
- A link with no code offers only "Disconnect"; a dead link first invites "Start microphone".
- **Fix:** a status line, a large labelled level meter, and two toggles (Camera, Record). Everything else appears only
  when it applies.
- Bead: `karaoke-frontend-phone-mic-screen`.

![The host's remote with an empty queue](review-2/remote-empty-phone.png)

**R4. Adding a song is at the bottom of the remote.** Medium. C1.
- A guest opens the remote to add a song. They meet an empty card (nothing is singing), a card with "Add a mic" and
  "Disconnect", the queue, and then, under a name box and the "Fair rotation" setting, the search.
- The results start under the fixed button.
- **Fix:** search first. The name is asked once. Fair rotation is a host's setting.
- Bead: `karaoke-frontend-phone-add-song-first`.

![A take-over request on the singer's phone](review-2/remote-takeover-asking-phone.png)

**R5. A take-over is asked quietly and refused silently.** High. C7, C9.
- The request appears as a line of text and two plain buttons, "Allow" and "No", inside the first card. The singer is
  looking at the TV. Nothing vibrates, and nothing shows how long they have.
![The asker's phone after the singer said no](review-2/remote-takeover-refused-phone.png)

- When the singer refuses, the asker's phone goes on saying "Asked. The phone that queued it decides."
- A partner joining as a duet changes a name on the TV's heading and nothing else.
- **Fix:** a sheet over the bottom of the screen with a countdown and a vibration, "Keep my turn" as the primary
  answer; the asker is told the answer; a join gets a short pop on the TV and both phones.
- Bead: `karaoke-frontend-phone-takeover-prompt`.

![Signing in on the microphone page](review-2/phone-join-phone.png)

**R6. Signing in on the phone is a desktop form, centred.** Low. C5, C6.
- Labels sit beside narrow boxes, "Sign in" and "Create account" look the same, and the page has no `main` landmark.
- The first audit's contrast fault on "Start microphone" is fixed: the button is the accent with dark text, 6.71:1.
- **Fix:** labels over full-width boxes, one primary, a landmark.
- Bead: `karaoke-frontend-a11y-phone` (updated).

**R7. Removing a turn is one tap with no way back.** Low. C7.
- Unchanged since it was raised. The fix is a toast with Undo for 5 s (D7).
- Bead: `karaoke-frontend-remote-remove-undo` (updated with the values).

## Account and admin

![Sign in](review-2/account-guest-desktop.png)

**A1. The account page is a list of paragraphs.** Low. C5.
- The gap the first audit found between the password hint and the buttons is still there.
- Signed in, Passkeys, Authenticator app and Delete my account run on with no separation, and the deletion warning is
  four lines of amber.
- **Fix:** one card per section, and the form on the form measure.
- Bead: `karaoke-frontend-account-polish`.

![Manage accounts](review-2/admin-desktop.png)

**A2. Deleting an account looks like every other button.** Low. C6, C7.
- Each player has four or five buttons of one weight; Delete is one of them.
- The confirmation is the browser's own dialog.
- **Fix:** Delete as a danger button behind the design system's dialog, and the rarer actions behind "More".
- Bead: `karaoke-frontend-admin-actions`.

## The other pages

![The first-run guide](review-2/welcome-desktop.png)

**O1. The guide's finished steps are empty boxes.** Low. C7.
- A finished step is a card with a heading and a green edge: no tick, no word, nothing about what was done.
- The current step has a blank band above its text.
- Step 4 sends people to the player with no song.
- Bead: `karaoke-frontend-welcome-polish`.

![An upload that failed](review-2/add-error-desktop.png)

**O2. Add a song still speaks to developers, and its failure state is stuck.** Low. C7.
- The lyrics field is still labelled with a JSON format.
- After a failed upload the page goes on saying "Uploading..." beside "audio is not readable wav audio".
- The file choosers are the browser's own light buttons, and the links at the end are small text.
- Bead: `karaoke-frontend-add-song-polish`.

![The lyrics editor](review-2/lyrics-desktop.png)

**O3. The lyrics editor shows times as the computer stores them.** Low. C3.
- Lines start at "15.39999" and "22.59999".
- Bead: `karaoke-frontend-lyrics-times`.

**O4. Four pages end in a sentence.** Low. C7.
- The lab with one separation still shows its excerpt boxes and no way on. The recordings page, empty, says to sing a
  song without a link to one. The page that plays one recording says its link is incomplete, in amber, with no way
  home.
- Bead: `karaoke-frontend-dead-ends`.

## Outcome

| Finding | Severity | Bead |
|---|---|---|
| D1 ad hoc type sizes | Medium | `karaoke-frontend-ds-type-scale`, `-ds-adopt-chrome`, `-ds-adopt-play`, `-ds-adopt-phone` |
| D2 no spacing rhythm or grid | Medium | `karaoke-frontend-ds-spacing-layout` |
| D3 control states and touch size | Medium | `karaoke-frontend-ds-control-states` |
| D4 colour roles, control edges | Medium | `karaoke-frontend-ds-colour-roles` |
| D5 light theme incomplete | Low | `karaoke-frontend-ds-colour-roles`, `karaoke-frontend-light-theme` |
| D6 timings by hand | Low | `karaoke-frontend-ds-motion` |
| D7 stale messages | Medium | `karaoke-frontend-feedback-components` |
| D8 names and song labels | Low | `karaoke-frontend-ds-names-labels` |
| D9 header | Low | `karaoke-frontend-header-polish` |
| L1 purpose below the host's tools | High | `karaoke-frontend-library-sing-first` |
| L2 song rows | Medium | `karaoke-frontend-library-song-rows` |
| L3 empty states | Medium | `karaoke-frontend-library-empty-states` |
| L4 processing queue | Medium | `karaoke-frontend-library-processing` |
| L5 tonight's queue | Medium | `karaoke-frontend-library-tonight` |
| L6 two pages for the same files | Low | `karaoke-frontend-library-one-manage-place` |
| P1 fixed bar covers the page | High | `karaoke-frontend-play-phone-transport` |
| P2 browser dialog at the score | High | `karaoke-frontend-play-guest-name` |
| P3 results | Medium | `karaoke-frontend-play-results` |
| P4 page does not step back | Medium | `karaoke-frontend-play-singing-recedes` |
| P5 heading | Medium | `karaoke-frontend-play-song-heading` |
| P6 control groups | Low | `karaoke-frontend-play-controls-groups` |
| P7 score reveal | Low | `karaoke-frontend-play-score-reveal` |
| T1 no hand-over | High | `karaoke-frontend-tv-turn-transitions` |
| T2 mouse controls, join code leaves | High | `karaoke-frontend-party-join-always` |
| T3 results on the TV | Medium | `karaoke-frontend-party-results` |
| T4 start, idle and end | Medium | `karaoke-frontend-party-states` |
| T5 stage fit | Medium | `karaoke-frontend-party-stage-fit` |
| R1 host's skip on every phone | High | `karaoke-frontend-phone-action-by-role` |
| R2 two phone pages | High | `karaoke-phone-unified` |
| R3 microphone page | Medium | `karaoke-frontend-phone-mic-screen` |
| R4 adding a song is last | Medium | `karaoke-frontend-phone-add-song-first` |
| R5 take-over prompt | High | `karaoke-frontend-phone-takeover-prompt` |
| R6 phone sign-in | Low | `karaoke-frontend-a11y-phone` |
| R7 remove with no undo | Low | `karaoke-frontend-remote-remove-undo` |
| A1 account page | Low | `karaoke-frontend-account-polish` |
| A2 admin actions | Low | `karaoke-frontend-admin-actions` |
| O1 first-run guide | Low | `karaoke-frontend-welcome-polish` |
| O2 add a song | Low | `karaoke-frontend-add-song-polish` |
| O3 lyric times | Low | `karaoke-frontend-lyrics-times` |
| O4 dead ends | Low | `karaoke-frontend-dead-ends` |

None was rejected. Once these are in, `karaoke-frontend.12` takes its screenshot baselines from the result, at the four
sizes used here.
