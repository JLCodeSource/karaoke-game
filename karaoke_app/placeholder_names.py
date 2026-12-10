"""Placeholder names: the 'Track 01' and 'Unknown Artist' a ripper or a tagger leaves when it does not know.

The patterns live here, once. They are matched against the whole name, case-insensitively, after trimming, and are
written so that Postgres's ``~*`` reads them the same way (the library's "Name unknown" filter keeps a flag in the
database that a migration fills with a copy of these).
"""

import re

_TRACK = r"(?:audio\s*)?track\s*0*\d+"
TITLE_PATTERNS = (
    rf"{_TRACK}",  # Track 01, Track01, AudioTrack 3
    rf"\d+\s*[-._]\s*{_TRACK}",  # 01 - Track 1
    r"(?:unknown|untitled|no title|unknown title)",
)
ARTIST_PATTERNS = (
    r"[<\[(]?\s*unknown(?:\s+artist)?\s*[>\])]?",  # Unknown, Unknown Artist, <unknown>, [Unknown]
    r"no artist",
)

_TITLE = [re.compile(rf"^(?:{p})$", re.IGNORECASE) for p in TITLE_PATTERNS]
_ARTIST = [re.compile(rf"^(?:{p})$", re.IGNORECASE) for p in ARTIST_PATTERNS]


def _matches(patterns: list[re.Pattern[str]], name: str | None) -> bool:
    text = (name or "").strip()
    return not text or any(p.match(text) for p in patterns)


def is_placeholder_title(title: str | None) -> bool:
    return _matches(_TITLE, title)


def is_placeholder_artist(artist: str | None) -> bool:
    return _matches(_ARTIST, artist)


def has_placeholder_name(title: str | None, artist: str | None) -> bool:
    """True when the title or the artist is empty or a placeholder."""
    return is_placeholder_title(title) or is_placeholder_artist(artist)
