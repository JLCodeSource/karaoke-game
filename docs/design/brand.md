# The Karaoke Knight brand

The logo, the icons and the colours that go with them. The colour roles and their contrast figures are in
[`review-2.md`](review-2.md), under "Colour: roles".

## The logo

The mark is a held microphone whose head is a knight's helm: an eye slit, three vents where the grille would be, and
a plume sweeping back from the crown. The wordmark is "KARAOKE KNIGHT" in two lines, drawn letter by letter as
paths, so it needs no font.

| File (`frontend/img/brand/`) | What | Use it on |
|---|---|---|
| `mark.svg` | the mark, rose helm and teal plume | dark grounds |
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
  light ground (its rose is 2.64:1 there).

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

The pictures are of the pages' own markup and styles, with the state set by hand: no page offers the light theme
yet, and the party screen is always dark.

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

## The concepts considered

![The three concepts, each at 256, 64, 32 and 16 px on the dark and the light ground](brand/concepts.png)

| Concept | Idea | Verdict |
|---|---|---|
| A (`brand/concept-a-crest.svg`) | a helm seen from the front, with a microphone standing as its crest | reads as a knight first; the microphone shrinks to a dot at 32 px and below |
| **B** (`brand/concept-b-helm-mic.svg`) | the microphone wears the helm | **chosen**: one silhouette says both words, and the plume carries the second colour |
| C (`brand/concept-c-shield.svg`) | a shield charged with a microphone | the clearest at 16 px, but a shield with a symbol reads as a security product |
