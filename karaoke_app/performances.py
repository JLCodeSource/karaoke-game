"""
Performances: a signed-in player's score for a song, kept on the server so it follows them to any screen.

``details`` holds what else the results screen knows (grade counts, longest streak, key and speed, per-line
percentages) without needing a migration when that grows. A song's board shows each player's best.
"""

import hashlib
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, delete, func, select, update
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from catalog import Base, Song
from players import MAX_NAME, Player, tidy_name
from singing_queue import QueueEntry


class Performance(Base):
    __tablename__ = "performances"
    __table_args__ = (
        Index("ix_performances_song_score", "song_id", "score"),
        Index("ix_performances_player_created", "player_id", "created_at"),
    )

    performance_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    # NULL while a guest's score waits to be claimed: then guest_name and claim_hash (SHA-256 of the guest's token) are set
    player_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("players.player_id", ondelete="CASCADE"), nullable=True
    )
    guest_name: Mapped[str | None] = mapped_column(String(MAX_NAME), nullable=True)
    claim_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    song_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("songs.song_id", ondelete="CASCADE"))
    score: Mapped[int] = mapped_column(Integer)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


@dataclass(frozen=True)
class Recorded:
    performance_id: str
    rank: int  # this score's place among the players' bests on the song (1 = top)
    personal_best: bool


class SavedSinger(TypedDict):
    """Whose a turn's result became: a player's account, or a guest's name."""

    name: str
    player: bool


class NightEntry(TypedDict):
    """One singer's night: total score, songs sung, best combo and Perfects."""

    name: str
    total: int
    songs: int
    best_combo: int
    perfects: int


MIN_CLAIM_TOKEN = 20
OLDEST_TURN = timedelta(days=1)  # a turn's result is saved when it is sung, not days later


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _count(details: dict[str, Any], group: str, field: str) -> int:
    """``details[group][field]`` as a count; 0 when it is missing or not a count (details come from the client)."""
    counts = details.get(group)
    value = counts.get(field) if isinstance(counts, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


class UnknownSongError(LookupError):
    pass


@dataclass(frozen=True)
class OwnedTurn:
    player_id: str
    song_id: str


class UnknownTurnError(LookupError):
    pass


class TurnNotOpenError(ValueError):
    """The turn has no result to save now: still waiting, already saved, or too old."""


async def _sung_turn(session: AsyncSession, entry_id: str, *, for_update: bool = False) -> QueueEntry:
    """The turn, once the TV has played it and while it is no older than ``OLDEST_TURN``."""
    try:
        key = uuid.UUID(entry_id)
    except ValueError as err:
        raise UnknownTurnError(entry_id) from err
    entry = await session.get(QueueEntry, key, with_for_update=for_update)
    if entry is None:
        raise UnknownTurnError(entry_id)
    if entry.status == "waiting" or entry.created_at < datetime.now(UTC) - OLDEST_TURN:
        raise TurnNotOpenError(entry_id)
    return entry


class Performances:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def record(self, player_id: str, song_id: str, score: int, details: dict[str, Any]) -> Recorded:
        async with self.sessions() as session, session.begin():
            if await session.get(Song, uuid.UUID(song_id)) is None:
                raise UnknownSongError(song_id)
            best_before = (
                await session.execute(
                    select(func.max(Performance.score)).where(
                        Performance.player_id == uuid.UUID(player_id), Performance.song_id == uuid.UUID(song_id)
                    )
                )
            ).scalar_one()
            row = Performance(
                performance_id=uuid.uuid4(),
                player_id=uuid.UUID(player_id),
                song_id=uuid.UUID(song_id),
                score=score,
                details=details,
            )
            session.add(row)
        board = await self.board(song_id, limit=10_000)
        rank = 1 + sum(1 for entry in board if entry["score"] > score)
        return Recorded(str(row.performance_id), rank, best_before is None or score > best_before)

    async def record_guest(
        self, name: str, song_id: str, score: int, details: dict[str, Any], claim_token: str | None = None
    ) -> tuple[str, str]:
        """A score for a guest, kept until a player claims it with the token: returns (performance id, token).

        A token the guest already holds is reused so all their scores can be claimed together; only its hash is stored.
        """
        name = tidy_name(name)
        if not name:
            msg = "A name is needed"
            raise ValueError(msg)
        token = claim_token if claim_token and len(claim_token) >= MIN_CLAIM_TOKEN else secrets.token_urlsafe(32)
        async with self.sessions() as session, session.begin():
            if await session.get(Song, uuid.UUID(song_id)) is None:
                raise UnknownSongError(song_id)
            row = Performance(
                performance_id=uuid.uuid4(),
                player_id=None,
                guest_name=name,
                claim_hash=_hash(token),
                song_id=uuid.UUID(song_id),
                score=score,
                details=details,
            )
            session.add(row)
        return str(row.performance_id), token

    async def record_turn(
        self,
        entry_id: str,
        score: int,
        details: dict[str, Any],
        *,
        own: Mapping[str, tuple[int, dict[str, Any]]] | None = None,
        on_accounts: bool = True,
    ) -> list[SavedSinger]:
        """The result of a turn the TV played, for each of its singers.

        ``own`` holds the score and details of a singer who was scored on their own (a duet's second voice), by name;
        every other singer of the turn gets ``score``.

        Only the player who joined the turn signed in (``QueueEntry.player_id``) gets it on their account; every other
        name is a guest's, so a screen that isn't signed in can never put a score on anyone else's account. Without
        ``on_accounts`` (no host signed in on the TV) every singer is a guest.
        """
        saved: list[SavedSinger] = []
        async with self.sessions() as session, session.begin():
            entry = await _sung_turn(session, entry_id, for_update=True)  # two saves of one turn: the second waits
            if entry.scored_at is not None:
                raise TurnNotOpenError(entry_id)
            entry.scored_at = func.now()
            joined = await session.get(Player, entry.player_id) if entry.player_id and on_accounts else None
            scored = {name.casefold(): result for name, result in (own or {}).items()}
            for name in entry.singers:
                theirs, their_details = scored.get(name.casefold(), (score, details))
                owner = joined if joined and name.casefold() == joined.name.casefold() else None
                session.add(
                    Performance(
                        performance_id=uuid.uuid4(),
                        player_id=owner.player_id if owner else None,
                        guest_name=None if owner else tidy_name(name),
                        song_id=entry.song_id,
                        score=theirs,
                        details=their_details,
                        created_at=func.clock_timestamp(),  # in the singers' order, though in one transaction
                    )
                )
                saved.append(SavedSinger(name=owner.name if owner else name, player=owner is not None))
        return saved

    async def turn_owner(self, entry_id: str) -> OwnedTurn:
        """The account a sung turn belongs to: the player who queued it signed in, with their own name among its singers.

        Whoever is signed in on the TV has no say. A turn still waiting, older than ``OLDEST_TURN`` or nobody's has none.
        """
        async with self.sessions() as session:
            entry = await _sung_turn(session, entry_id)
            joined = await session.get(Player, entry.player_id) if entry.player_id else None
            if joined is None or joined.name.casefold() not in {name.casefold() for name in entry.singers}:
                raise TurnNotOpenError(entry_id)
            return OwnedTurn(player_id=str(joined.player_id), song_id=str(entry.song_id))

    async def claim(self, player_id: str, claim_token: str) -> int:
        """Move the guest's scores under the token to the player; how many moved (0 for an unknown or used token)."""
        async with self.sessions() as session, session.begin():
            result = await session.execute(
                update(Performance)
                .where(Performance.claim_hash == _hash(claim_token), Performance.player_id.is_(None))
                .values(player_id=uuid.UUID(player_id), guest_name=None, claim_hash=None)
            )
            return int(getattr(result, "rowcount", 0))

    async def board(self, song_id: str, limit: int = 10) -> list[dict[str, Any]]:
        """Each player's best score on the song, highest first (earliest first among equals)."""
        best = (
            select(
                Performance.player_id, func.max(Performance.score).label("score"), func.min(Performance.created_at).label("at")
            )
            .where(Performance.song_id == uuid.UUID(song_id))
            .group_by(Performance.player_id)
            .subquery()
        )
        query = (
            select(Player.player_id, Player.name, best.c.score, best.c.at)
            .join(best, best.c.player_id == Player.player_id)
            .order_by(best.c.score.desc(), best.c.at)
            .limit(limit)
        )
        async with self.sessions() as session:
            return [
                {"player_id": str(pid), "name": name, "score": score, "at": at.isoformat()}
                for pid, name, score, at in (await session.execute(query)).all()
            ]

    async def night(self, since: datetime, limit: int = 20) -> list[NightEntry]:
        """Each singer's results since ``since``: total score, songs sung, best combo and Perfects; highest total first.

        Guests count under their name: the night is the room's, unlike a song's board.
        """
        query = (
            select(Performance.player_id, Player.name, Performance.guest_name, Performance.score, Performance.details)
            .outerjoin(Player, Player.player_id == Performance.player_id)
            .where(Performance.created_at >= since)
            .order_by(Performance.created_at)
        )
        async with self.sessions() as session:
            rows = (await session.execute(query)).all()
        singers: dict[str, NightEntry] = {}
        for player_id, name, guest, score, details in rows:
            key = str(player_id) if player_id else f"guest:{guest}"
            singer = singers.setdefault(key, NightEntry(name=name or guest, total=0, songs=0, best_combo=0, perfects=0))
            singer["total"] += score
            singer["songs"] += 1
            singer["best_combo"] = max(singer["best_combo"], _count(details, "combo", "best"))
            singer["perfects"] += _count(details, "judgements", "perfect")
        return sorted(singers.values(), key=lambda singer: -singer["total"])[:limit]

    async def history(self, player_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """A player's latest performances, newest first."""
        query = (
            select(Performance, Song)
            .join(Song, Song.song_id == Performance.song_id)
            .where(Performance.player_id == uuid.UUID(player_id))
            .order_by(Performance.created_at.desc())
            .limit(limit)
        )
        async with self.sessions() as session:
            return [
                {
                    "performance_id": str(p.performance_id),
                    "song_id": str(p.song_id),
                    "title": s.doc.title,
                    "artist": s.doc.artist,
                    "score": p.score,
                    "details": p.details,
                    "at": p.created_at.isoformat(),
                }
                for p, s in (await session.execute(query)).all()
            ]

    async def delete_one(self, player_id: str, performance_id: str) -> bool:
        """Remove one of the player's own results; False when it is not theirs (or not an id)."""
        try:
            wanted = uuid.UUID(performance_id)
        except ValueError:
            return False
        async with self.sessions() as session, session.begin():
            result = await session.execute(
                delete(Performance).where(Performance.performance_id == wanted, Performance.player_id == uuid.UUID(player_id))
            )
            return int(getattr(result, "rowcount", 0)) > 0

    async def delete_all(self, player_id: str) -> int:
        """Remove every result the player has; how many."""
        async with self.sessions() as session, session.begin():
            result = await session.execute(delete(Performance).where(Performance.player_id == uuid.UUID(player_id)))
            return int(getattr(result, "rowcount", 0))
