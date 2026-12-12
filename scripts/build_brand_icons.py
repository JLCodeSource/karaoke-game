"""Build the app's icons from the brand's SVGs."""

from collections.abc import Callable
from pathlib import Path

Render = Callable[[str, int], bytes]  # an SVG document and a size in pixels -> a square PNG of that size


def png_size(data: bytes) -> tuple[int, int]:  # noqa: ARG001 -- a stub: the test commit adds only the names
    return (0, 0)


def ico_sizes(data: bytes) -> list[int]:  # noqa: ARG001 -- a stub
    return []


def build(frontend: Path, render: Render) -> list[Path]:  # noqa: ARG001 -- a stub
    return []
