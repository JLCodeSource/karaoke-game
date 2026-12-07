"""Pure rules of the singing queue: tidy singer names, and fair rotation.

Fair rotation thinks in rounds: a singer's first waiting turn is in round 0, their second in round 1, and so on (a
duet is in the round of its busiest singer; open turns, for anyone, count as one more singer). A new turn goes after
the last waiting turn in its own round or an earlier one, so nobody gets a second turn before everyone has had one.
"""

import hmac

MAX_SINGERS = 4
MAX_NAME = 24
OPEN = "\0open"  # the singer key for turns open to anyone


def clean_singers(names: list[str]) -> list[str]:
    """Trimmed, shortened, without blanks or repeats (ignoring case), at most MAX_SINGERS."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in names:
        name = " ".join(str(raw).split())[:MAX_NAME]
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out[:MAX_SINGERS]


def _keys(singers: list[str]) -> list[str]:
    return [s.casefold() for s in singers] or [OPEN]


def rounds(waiting: list[list[str]]) -> list[int]:
    """The round of each waiting turn, in queue order."""
    turns: dict[str, int] = {}
    out = []
    for singers in waiting:
        keys = _keys(singers)
        out.append(max(turns.get(k, 0) for k in keys))
        for k in keys:
            turns[k] = turns.get(k, 0) + 1
    return out


def fair_index(waiting: list[list[str]], singers: list[str]) -> int:
    """Where a new turn for ``singers`` goes among the waiting turns (0 = first)."""
    keys = _keys(singers)
    mine = max(sum(1 for s in waiting if k in _keys(s)) for k in keys)
    index = 0
    for i, r in enumerate(rounds(waiting)):
        if r <= mine:
            index = i + 1
    return index


def same_owner(added_by: str | None, owner: str | None) -> bool:
    """Whether a turn was queued by this owner, compared in constant time; a turn with no owner is nobody's."""
    return added_by is not None and owner is not None and hmac.compare_digest(added_by.encode(), owner.encode())
