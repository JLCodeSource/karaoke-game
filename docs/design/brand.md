# The Karaoke Knight brand

The logo, the icons and the colours that go with them. The colour roles and their contrast figures are in
[`review-2.md`](review-2.md), under "Colour: roles".

## The logo

The mark is a held microphone whose head is a knight's helm: an eye slit, three vents where the grille would be, and
a plume sweeping back from the crown. The wordmark is "KARAOKE KNIGHT" in two lines, drawn letter by letter as
paths, so it needs no font.

| File (`frontend/img/brand/`) | What | Use it on |
|---|---|---|
| `mark.svg` | the mark, violet helm and teal plume | dark grounds |
| `mark-on-light.svg` | the mark in the light theme's colours | light grounds |
| `mark-mono.svg` | the mark in one colour | print, a single ink, or as a CSS mask in any colour |
| `lockup.svg` | the mark with the wordmark | dark grounds |
| `lockup-on-light.svg` | the lockup in the light theme's colours | light grounds |
| `lockup-mono.svg` | the lockup in one colour | print, a single ink, or as a CSS mask |

![The lockup on the dark ground, on the light ground and in one colour](brand/lockups.png)

- **Colours:** the helm is `--accent`, the plume is `--cool`, "Karaoke" is `--ink` and "Knight" is `--accent`. The
  files hold the tokens' values, and `tests/test_brand.py` fails if the two differ: change the tokens and the logo
  together.
- **Size:** the mark is drawn on a 64-unit square. Show it no smaller than 24 px; below that use `favicon.svg`,
  which is the helm and plume alone with a wider eye slit and no vents. The lockup is no narrower than 120 px.
- **Space:** keep clear space of a quarter of the mark's height on every side.
- **Don't** recolour the parts separately, stretch it, set it on a photograph, or put the dark-ground version on a
  light ground (its violet is 2.12:1 there).

## Where the pages use it

- **The header** shows the mark before the name. `ui.css` draws `mark-mono.svg` as a mask filled with the name's
  colour, so it follows the theme.
- **Page titles** read `<Page> · Karaoke Knight`.
- **The party screen** shows the lockup on its start state and its idle state (`.brand-lockup`).

| | Dark | Light |
|---|---|---|
| The header | ![The header, dark](brand/header-dark.png) | ![The header, light](brand/header-light.png) |
| A phone (375 px) | ![The library on a phone, dark](brand/phone-library-dark.jpg) | ![The library on a phone, light](brand/phone-library-light.jpg) |

| The party screen's start state (1920 x 1080) | Its idle state |
|---|---|
| ![Start the night](brand/tv-start.jpg) | ![Nobody is singing yet](brand/tv-idle.jpg) |

The pictures are of the pages served as plain files, with no server behind them (hence "Queue request failed"),
and with the state set by hand: no page offers the light theme yet, and the party screen is always dark.

## Icons

| File (`frontend/`) | Size | For |
|---|---|---|
| `favicon.svg` | any | browser tabs |
| `favicon.ico` | 16, 32, 48 | browsers that take no SVG favicon |
| `apple-touch-icon.png` | 180 | an iPhone's or iPad's home screen |
| `img/brand/icon-192.png`, `icon-512.png` | 192, 512 | the manifest, purpose `any` |
| `img/brand/icon-maskable-192.png`, `icon-maskable-512.png` | 192, 512 | the manifest, purpose `maskable` |

The PNG and ICO files are built from three hand-drawn sources: `favicon.svg`, `img/brand/icon.svg` and
`img/brand/icon-maskable.svg` (the mark inside the middle four fifths, which every mask shape keeps). After changing
a source, rebuild and commit the results:

```bash
uv run scripts/build_brand_icons.py
```

![The favicon, the app icon, the maskable icon, and the maskable icon under a round mask](brand/icons.png)

`manifest.webmanifest` names the app and lists the icons. Its `display` is `browser`: the app opens in a browser
tab as it does today, and a phone's "Add to Home screen" gets the name and the icon.

## The palette

The accent is royal violet. With the teal plume, the night-blue ground and the pale ink it is the whole brand
palette; every contrast figure is in [`review-2.md`](review-2.md), under "Colour: roles".

| | Dark | Light |
|---|---|---|
| `--accent` (the helm, "Knight") | `#b79bff` | `#6a3fd0` |
| `--accent-hover` | `#cdb9ff` | `#5932b3` |
| `--accent-pressed` | `#9b7df2` | `#492894` |
| `--accent-soft` | `#2b2254` | `#ede6fd` |
| `--accent-ink` (text on violet) | `#140b2e` | `#ffffff` |
| `--cool` (the plume) | `#5eead4` | `#0f766e` |

`tokens.css` holds `--accent`, `--accent-ink` and `--cool` today; the hover, pressed and soft tokens arrive with
`karaoke-frontend-ds-colour-roles`. No token is pink or magenta, and a test keeps it so.

Three directions were drawn, each checked at WCAG AA in both themes. Each row of the sheet shows one: the lockup,
the mark at four sizes, the header, a primary button at rest, hovered and pressed, a selected control, and the party
screen's start state. Dark is on the left and light on the right.

![Brass, steel blue and royal violet, each in the dark and the light theme](brand/palettes.png)

| Direction | Accent, dark and light | Plume | Verdict |
|---|---|---|---|
| Brass | `#f2c14e`, `#8a5a00` | teal | the most knightly, but it sits beside the amber of a warning, and browns on light grounds |
| Steel blue | `#7ea8ff`, `#2456c8` | brass | calm and safe in both themes, but close to the link colour |
| **Royal violet** | `#b79bff`, `#6a3fd0` | teal | **chosen by the maintainer**: clashes with no other role and is even across the themes |

One thing violet moved: a note waiting on the roll was an indigo, which beside a violet "sung" note could not be told
apart, so `--note` is now a slate.

## The concepts considered

![The three concepts, each at 256, 64, 32 and 16 px on the dark and the light ground](brand/concepts.png)

| Concept | Idea | Verdict |
|---|---|---|
| A (`brand/concept-a-crest.svg`) | a helm seen from the front, with a microphone standing as its crest | reads as a knight first; the microphone shrinks to a dot at 32 px and below |
| **B** (`brand/concept-b-helm-mic.svg`) | the microphone wears the helm | **chosen**: one silhouette says both words, and the plume carries the second colour |
| C (`brand/concept-c-shield.svg`) | a shield charged with a microphone | the clearest at 16 px, but a shield with a symbol reads as a security product |
