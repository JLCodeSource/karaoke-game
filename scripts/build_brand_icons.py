# /// script
# requires-python = ">=3.12"
# dependencies = ["resvg-py==0.5.0"]
# ///
"""Build the app's icons from the brand's SVGs: ``uv run scripts/build_brand_icons.py``.

The sources are drawn by hand: ``frontend/favicon.svg`` (the small mark on a tile) and, in ``frontend/img/brand/``,
``icon.svg`` (the whole mark on a tile) and ``icon-maskable.svg`` (the mark inside the safe middle of a full square).
This script draws them at each size a browser or a phone asks for and writes the PNG files and ``favicon.ico`` beside
them. Run it after changing a source, and commit what it writes. ``uv`` reads the renderer it needs from the block
above, so nothing has to be installed first.
"""

import re
import struct
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

Render = Callable[[str, int], bytes]  # an SVG document and a size in pixels -> a square PNG of that size

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
VIEW_BOX = re.compile(r'viewBox="0 0 (\d+) (\d+)"')
ICO_SOURCE = "favicon.svg"
ICO_SIZES = (16, 32, 48)


@dataclass(frozen=True)
class Icon:
    """One PNG to write: where (relative to frontend/), from which SVG, how big, and how much of the drawing."""

    path: str
    source: str
    side: int
    keep: float = 1.0  # the middle part of the drawing to show: 1 is all of it


ICONS = (
    Icon("img/brand/icon-192.png", "img/brand/icon.svg", 192),
    Icon("img/brand/icon-512.png", "img/brand/icon.svg", 512),
    Icon("img/brand/icon-maskable-192.png", "img/brand/icon-maskable.svg", 192),
    Icon("img/brand/icon-maskable-512.png", "img/brand/icon-maskable.svg", 512),
    # iOS shows the whole square and rounds it itself: the maskable drawing, cut to the part a mask always keeps
    Icon("apple-touch-icon.png", "img/brand/icon-maskable.svg", 180, keep=0.8),
)


class NotPngError(ValueError):
    def __init__(self) -> None:
        super().__init__("not a PNG")


def png_size(data: bytes) -> tuple[int, int]:
    """A PNG's width and height, from its header."""
    if not data.startswith(PNG_SIGNATURE) or data[12:16] != b"IHDR":
        raise NotPngError
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def middle(svg: str, keep: float) -> str:
    """The SVG showing only the middle ``keep`` of its drawing, each way."""
    if keep == 1:
        return svg

    def cut(box: re.Match[str]) -> str:
        width, height = int(box.group(1)), int(box.group(2))
        left, top = width * (1 - keep) / 2, height * (1 - keep) / 2
        return f'viewBox="{left:g} {top:g} {width * keep:g} {height * keep:g}"'

    return VIEW_BOX.sub(cut, svg, count=1)


def ico(pngs: list[bytes]) -> bytes:
    """An ICO file holding each PNG as it is (every browser that asks for favicon.ico reads PNG entries)."""
    header = struct.pack("<HHH", 0, 1, len(pngs))
    entries, offset = b"", len(header) + 16 * len(pngs)
    for png in pngs:
        width, height = png_size(png)
        entries += struct.pack("<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    return header + entries + b"".join(pngs)


def ico_sizes(data: bytes) -> list[int]:
    """The width of each picture an ICO file holds, in order."""
    _reserved, _kind, count = struct.unpack("<HHH", data[:6])
    return [data[6 + 16 * index] or 256 for index in range(count)]


def build(frontend: Path, render: Render) -> list[Path]:
    """Write every icon under ``frontend`` and return the files written."""
    written = []
    for icon in ICONS:
        target = frontend / icon.path
        target.write_bytes(render(middle((frontend / icon.source).read_text(), icon.keep), icon.side))
        written.append(target)
    small = (frontend / ICO_SOURCE).read_text()
    fallback = frontend / "favicon.ico"
    fallback.write_bytes(ico([render(small, side) for side in ICO_SIZES]))
    return [*written, fallback]


def resvg(svg: str, side: int) -> bytes:  # pragma: no cover -- the real renderer, which only `uv run` installs
    import resvg_py

    return bytes(resvg_py.svg_to_bytes(svg_string=svg, width=side, height=side))


if __name__ == "__main__":
    for path in build(Path(__file__).resolve().parents[1] / "frontend", resvg):
        sys.stdout.write(f"{path}\n")
