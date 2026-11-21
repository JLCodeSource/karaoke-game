"""
Performances: a signed-in player's score for a song, kept on the server so it follows them to any screen.

``details`` holds what else the results screen knows (grade counts, longest streak, key and speed, per-line
percentages) without needing a migration when that grows. A song's board shows each player's best.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, func, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from catalog import Base, Song
from players import Player


class Performance(Base):
    __tablename__ = "performances"
    __table_args__ = (
        Index("ix_performances_song_score", "song_id", "score"),
        Index("ix_performances_player_created", "player_id", "created_at"),
    )

    performance_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    player_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("players.player_id", ondelete="CASCADE"))
    song_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("songs.song_id", ondelete="CASCADE"))
    score: Mapped[int] = mapped_column(Integer)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


@dataclass(frozen=True)
class Recorded:
    performance_id: str
    rank: int  # this score's place among the players' bests on the song (1 = top)
    personal_best: bool


class UnknownSongError(LookupError):
    pass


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
