"""
Ratings: quality assessments of separated stems, one row per judgement, kept in Postgres.

A listener hears an excerpt of a song's vocals or backing track, made with one separation option, and gives it 1-5.
The artist and title are copied in, in full, so a rating still reads on its own when the song is later removed from
the catalog (``song_id`` is deliberately not a foreign key). The ratings report compares options from these rows.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import CheckConstraint, DateTime, Float, Index, SmallInteger, String, Text, func, select
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from catalog import Base
from shared.schemas.song_package import SONG_ID_PATTERN
from shared.separation_options import SUPPLIED_OPTION, get_option

Stem = Literal["vocals", "backing"]
MAX_NOTE = 2000
MAX_EXCERPT_SECONDS = 600
MAX_PAGE = 1000


def _known_option(name: str) -> str:
    """An option of the registry, or the stems that came with the upload."""
    return name if name == SUPPLIED_OPTION else get_option(name).name


class Rating(Base):
    __tablename__ = "ratings"
    __table_args__ = (
        CheckConstraint("score BETWEEN 1 AND 5", name="ck_ratings_score"),
        CheckConstraint("stem IN ('vocals', 'backing')", name="ck_ratings_stem"),
        CheckConstraint("excerpt_start >= 0", name="ck_ratings_excerpt_start"),
        CheckConstraint("excerpt_duration > 0", name="ck_ratings_excerpt_duration"),
        Index("ix_ratings_song", "song_id"),
        Index("ix_ratings_option_stem", "option", "stem"),
        Index("ix_ratings_created", "created_at"),
    )

    rating_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    song_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    artist: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    excerpt_start: Mapped[float] = mapped_column(Float)  # seconds into the song
    excerpt_duration: Mapped[float] = mapped_column(Float)
    option: Mapped[str] = mapped_column(String(64))
    stem: Mapped[str] = mapped_column(String(16))
    score: Mapped[int] = mapped_column(SmallInteger)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NewRating(BaseModel):
    """One judgement as a client sends it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    song_id: str = Field(pattern=SONG_ID_PATTERN)
    artist: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=500)
    excerpt_start: float = Field(ge=0)
    excerpt_duration: float = Field(gt=0, le=MAX_EXCERPT_SECONDS)
    option: Annotated[str, AfterValidator(_known_option)]
    stem: Stem
    score: int = Field(ge=1, le=5, strict=True)
    note: str | None = Field(default=None, max_length=MAX_NOTE)


class RatingOut(NewRating):
    rating_id: str
    created_at: str


def _out(row: Rating) -> RatingOut:
    return RatingOut.model_validate(
        {
            "rating_id": str(row.rating_id),
            "song_id": str(row.song_id),
            "artist": row.artist,
            "title": row.title,
            "excerpt_start": row.excerpt_start,
            "excerpt_duration": row.excerpt_duration,
            "option": row.option,
            "stem": row.stem,
            "score": row.score,
            "note": row.note,
            "created_at": row.created_at.isoformat(),
        }
    )


class Ratings:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def add(self, new: NewRating) -> str:
        """Keep a judgement; returns its id."""
        row = Rating(rating_id=uuid.uuid4(), **{**new.model_dump(), "song_id": uuid.UUID(new.song_id)})
        async with self.sessions() as session, session.begin():
            session.add(row)
        return str(row.rating_id)

    async def list(
        self, *, song_id: str | None = None, option: str | None = None, stem: Stem | None = None, limit: int = MAX_PAGE
    ) -> list[RatingOut]:
        """Judgements, newest first, narrowed by song, option and/or stem."""
        query = select(Rating).order_by(Rating.created_at.desc(), Rating.rating_id).limit(limit)
        if song_id is not None:
            query = query.where(Rating.song_id == uuid.UUID(song_id))
        if option is not None:
            query = query.where(Rating.option == option)
        if stem is not None:
            query = query.where(Rating.stem == stem)
        async with self.sessions() as session:
            rows = (await session.execute(query)).scalars().all()
        return [_out(row) for row in rows]
