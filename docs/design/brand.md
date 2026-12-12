# The Karaoke Knight brand

The logo, the icons and the colours that go with them. The colour roles and their contrast figures are in
[`review-2.md`](review-2.md), under "Colour: roles".

## The logo

The mark is a held microphone whose head is a knight's helm: an eye slit, three vents where the grille would be, and
a plume sweeping back from the crown. The wordmark is "KARAOKE KNIGHT" in two lines, drawn letter by letter as
paths, so it needs no font.

| File (`frontend/img/brand/`) | What | Use it on |
|---|---|---|
| `mark.svg` | the mark, brass helm and teal plume | dark grounds |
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
  light ground (its brass is 1.55:1 there).

## Where the pages use it

- **The header** shows the mark before the name. `ui.css` draws `mark-mono.svg` as a mask filled with the name's
  colour, so it follows the theme.
- **Page titles** read `<Page> · Karaoke Knight`.
- **The party screen** shows the lockup on its start state and its idle state (`.brand-lockup`).

The pages' buttons, header mark and selected states take the brass once `karaoke-frontend-ds-colour-roles` sets the
accent tokens to the palette below; until then they keep the colour they had. The first row of the sheet under "The
palette" shows the header, the buttons and the party screen's start state as they will look.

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

The accent is brass. With the teal plume, the night-blue ground and the pale ink it is the whole brand palette; the
values and every contrast figure are in [`review-2.md`](review-2.md), under "Colour: roles".

| | Dark | Light |
|---|---|---|
| `--accent` (the helm, "Knight") | `#f2c14e` | `#8a5a00` |
| `--accent-hover` | `#f8d47a` | `#744b00` |
| `--accent-pressed` | `#d9a531` | `#5e3d00` |
| `--accent-soft` | `#3a2f14` | `#fbefd2` |
| `--accent-ink` (text on brass) | `#1c1403` | `#ffffff` |
| `--cool` (the plume) | `#5eead4` | `#0f766e` |

Three directions with no pink were drawn, each checked at WCAG AA in both themes. Each row of the sheet shows one:
the lockup, the mark at four sizes, the header, a primary button at rest, hovered and pressed, a selected control,
and the party screen's start state. Dark is on the left and light on the right.

![Brass, steel blue and royal violet, each in the dark and the light theme](brand/palettes.png)

| Direction | Accent, dark and light | Plume | Verdict |
|---|---|---|---|
| **Brass** | `#f2c14e`, `#8a5a00` | teal | **chosen**: the most knightly, and the strongest on the dark party screen (11.3:1) |
| Steel blue | `#7ea8ff`, `#2456c8` | brass | calm and safe in both themes, but close to the link colour, and the least distinctive |
| Royal violet | `#b79bff`, `#6a3fd0` | teal | clashes with no other role and is even across the themes; reads less as a knight |

What brass costs: it sits beside the amber that meant "warning", so `--warn` moves to orange; and on a light ground
it has to darken to a brown to stay readable as text.

## The concepts considered

![The three concepts, each at 256, 64, 32 and 16 px on the dark and the light ground](brand/concepts.png)

| Concept | Idea | Verdict |
|---|---|---|
| A (`brand/concept-a-crest.svg`) | a helm seen from the front, with a microphone standing as its crest | reads as a knight first; the microphone shrinks to a dot at 32 px and below |
| **B** (`brand/concept-b-helm-mic.svg`) | the microphone wears the helm | **chosen**: one silhouette says both words, and the plume carries the second colour |
| C (`brand/concept-c-shield.svg`) | a shield charged with a microphone | the clearest at 16 px, but a shield with a symbol reads as a security product |
