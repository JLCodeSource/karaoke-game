"""WCAG 2.2 AA checks on the pages' markup and styles (karaoke-frontend.18, design audit X4 and N2).

axe ran over every page in the design audit. These pin what it found, so a page can't slip back.
"""

import re

from tests.frontend_support import PAGES


def test_every_table_header_names_its_column() -> None:
    """WCAG 1.3.1: a screen reader reads a column's header with each cell, so none may be empty."""
    for name, html in PAGES.items():
        for header in re.findall(r"<th\b[^>]*>(.*?)</th>", html, flags=re.S):
            text = re.sub(r"<[^>]+>", "", header).strip()
            labelled = re.search(r"<input\b[^>]*\baria-label=\"[^\"]+\"", header)
            assert text or labelled, f"{name} has an empty column header"
