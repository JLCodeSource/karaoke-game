"""scripts/build_brand_icons.py: the favicon, the home-screen icons and the manifest's icons, built from the brand's SVGs."""

import json
import shutil
import struct
import zlib
from pathlib import Path

import pytest

from scripts.build_brand_icons import build, ico_sizes, png_size
from tests.frontend_support import FRONTEND, theme

# Every icon the script writes, relative to frontend/, with the side of its square in pixels.
PNGS = {
    "apple-touch-icon.png": 180,
    "img/brand/icon-192.png": 192,
    "img/brand/icon-512.png": 512,
    "img/brand/icon-maskable-192.png": 192,
    "img/brand/icon-maskable-512.png": 512,
}
ICO = "favicon.ico"
ICO_SIZES = [16, 32, 48]
SOURCES = ["favicon.svg", "img/brand/icon.svg", "img/brand/icon-maskable.svg"]
MANIFEST = FRONTEND / "manifest.webmanifest"


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def blank_png(svg: str, size: int) -> bytes:
    """Stands in for the renderer: a real, transparent PNG of the size asked for."""
    assert svg.lstrip().startswith("<svg"), "the renderer is handed an SVG document"
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    rows = zlib.compress((b"\x00" + bytes(4 * size)) * size)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", rows) + _chunk(b"IEND", b"")


@pytest.fixture
def sources(tmp_path: Path) -> Path:
    """A frontend folder holding only the SVGs the icons are built from."""
    for name in SOURCES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(FRONTEND / name, tmp_path / name)
    return tmp_path


def test_a_png_says_its_own_size() -> None:
    assert png_size(blank_png("<svg/>", 48)) == (48, 48)


def test_something_that_is_no_png_has_no_size() -> None:
    with pytest.raises(ValueError, match="not a PNG"):
        png_size(b"GIF89a" + bytes(30))


def test_the_build_writes_every_icon_at_its_size(sources: Path) -> None:
    written = build(sources, blank_png)
    assert sorted(path.relative_to(sources).as_posix() for path in written) == sorted([*PNGS, ICO])
    for name, side in PNGS.items():
        assert png_size((sources / name).read_bytes()) == (side, side), name
    assert ico_sizes((sources / ICO).read_bytes()) == ICO_SIZES


def test_the_home_screen_icon_is_the_maskable_one_cut_to_its_safe_part(sources: Path) -> None:
    """iOS shows the whole square, so its icon is the middle four fifths of the maskable drawing."""
    seen: dict[int, str] = {}

    def remember(svg: str, size: int) -> bytes:
        seen[size] = svg
        return blank_png(svg, size)

    build(sources, remember)
    assert 'viewBox="6.4 6.4 51.2 51.2"' in seen[180]
    assert 'viewBox="0 0 64 64"' in seen[512]


@pytest.mark.parametrize("name", sorted(PNGS))
def test_the_built_icons_are_committed_at_their_sizes(name: str) -> None:
    assert png_size((FRONTEND / name).read_bytes()) == (PNGS[name], PNGS[name])


def test_the_favicon_fallback_holds_the_small_sizes() -> None:
    assert ico_sizes((FRONTEND / ICO).read_bytes()) == ICO_SIZES


def test_the_manifest_names_the_app_and_its_icons() -> None:
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["name"] == "Karaoke Knight"
    assert manifest["background_color"] == manifest["theme_color"] == theme("dark")["--bg"]
    listed = {(icon["purpose"], icon["sizes"]) for icon in manifest["icons"]}
    assert listed == {(purpose, f"{side}x{side}") for purpose in ("any", "maskable") for side in (192, 512)}
    for icon in manifest["icons"]:
        side = int(icon["sizes"].split("x")[0])
        assert png_size((FRONTEND / icon["src"]).read_bytes()) == (side, side), icon["src"]
        assert icon["type"] == "image/png"
