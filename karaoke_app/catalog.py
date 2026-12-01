"""
The song catalog in Postgres: one row per song.

Only what is filtered on or enforced is a real column (``song_id``, ``source_ref``, ``status``, times). Everything
else lives in ``doc``, a JSONB document validated by :class:`SongDoc` on the way in and out, so adding a field needs
no migration. Files themselves stay in object storage; the catalog records their keys and SHA-256 hashes.
"""

import uuid
from datetime import datetime
from typing import Any, Literal, Protocol, override

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, Dialect, Index, String, Text, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from shared.json_types import JSONObject

SongStatus = Literal["queued", "processing", "completed", "failed"]
Sort = Literal["newest", "oldest", "title", "artist"]
MAX_PAGE_SIZE = 200


class StoredFile(BaseModel):
    """One object in storage that belongs to a song."""

    key: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=0)


class SongDoc(BaseModel):
    """The flexible part of a song's record. Unknown fields are kept, so the document can grow without migrations."""

    model_config = ConfigDict(extra="allow")

    title: str = Field(min_length=1)
    artist: str | None = None
    language: str | None = None
    duration: float | None = None
    notes: str | None = None
    has_lyrics: bool = False
    has_cover: bool = False  # cover art is stored with the song (GET /api/v1/songs/{id}/cover)
    files: dict[str, StoredFile] = Field(default_factory=dict)  # role ("source", "vocals", ...) -> object
    processing: dict[str, str] = Field(default_factory=dict)  # stage ("separation", "melody") -> version
    lyric_offset: float = 0.0  # seconds added to every lyric time when playing
    difficulty: dict[str, Any] | None = None  # difficulty.Difficulty, set once the melody is known


class PydanticJSONB(TypeDecorator[SongDoc]):
    """Stores a SongDoc as JSONB and gives it back as a validated SongDoc."""

    impl = JSONB
    cache_ok = True

    @override
    def process_bind_param(self, value: SongDoc | JSONObject | None, dialect: Dialect) -> JSONObject | None:
        if value is None:
            return None
        return SongDoc.model_validate(value).model_dump(mode="json")

    @override
    def process_result_value(self, value: JSONObject | None, dialect: Dialect) -> SongDoc | None:
        return None if value is None else SongDoc.model_validate(value)


class Base(DeclarativeBase):
    pass


class Song(Base):
    __tablename__ = "songs"
    __table_args__ = (
        # One index for "documents containing these fields" queries, and trigram indexes for substring search.
        Index("ix_songs_doc", "doc", postgresql_using="gin", postgresql_ops={"doc": "jsonb_path_ops"}),
        Index("ix_songs_title_trgm", text("lower(doc->>'title') gin_trgm_ops"), postgresql_using="gin"),
        Index("ix_songs_artist_trgm", text("lower(doc->>'artist') gin_trgm_ops"), postgresql_using="gin"),
    )

    song_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    source_ref: Mapped[str | None] = mapped_column(Text, unique=True)
    status: Mapped[SongStatus] = mapped_column(String(16), default="queued", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    doc: Mapped[SongDoc] = mapped_column(PydanticJSONB)


class CatalogStore(Protocol):
    """What the processing, status and verify code needs from the catalog (Catalog; FakeCatalog in unit tests)."""

    async def add(
        self,
        song_id: str | uuid.UUID,
        doc: SongDoc,
        *,
        source_ref: str | None = None,
        status: SongStatus = "queued",
        created_at: datetime | None = None,
    ) -> Song: ...
    async def get(self, song_id: str | uuid.UUID) -> Song | None: ...
    async def set_status(self, song_id: str | uuid.UUID, status: SongStatus) -> bool: ...
    async def update_doc(self, song_id: str | uuid.UUID, **fields: object) -> SongDoc | None: ...
    async def all_songs(self) -> list[Song]: ...
    async def songs_with_status(self, *statuses: str) -> list[Song]: ...


class Catalog:
    """Reads and writes catalog rows. One short session per call."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def add(
        self,
        song_id: str | uuid.UUID,
        doc: SongDoc,
        *,
        source_ref: str | None = None,
        status: SongStatus = "queued",
        created_at: datetime | None = None,
    ) -> Song:
        """Insert a song. A duplicate song_id or source_ref raises sqlalchemy's IntegrityError."""
        song = Song(song_id=uuid.UUID(str(song_id)), source_ref=source_ref, status=status, doc=doc)
        if created_at is not None:
            song.created_at = created_at
        async with self.sessions() as session, session.begin():
            session.add(song)
        return song

    async def get(self, song_id: str | uuid.UUID) -> Song | None:
        async with self.sessions() as session:
            return await session.get(Song, uuid.UUID(str(song_id)))

    async def get_by_source_ref(self, source_ref: str) -> Song | None:
        async with self.sessions() as session:
            return (await session.execute(select(Song).where(Song.source_ref == source_ref))).scalar_one_or_none()

    async def set_status(self, song_id: str | uuid.UUID, status: SongStatus) -> bool:
        """Change a song's status; False when there is no such song."""
        async with self.sessions() as session, session.begin():
            song = await session.get(Song, uuid.UUID(str(song_id)))
            if song is None:
                return False
            song.status = status
        return True

    async def update_doc(self, song_id: str | uuid.UUID, **fields: object) -> SongDoc | None:
        """Merge ``fields`` into a song's document; None when there is no such song."""
        async with self.sessions() as session, session.begin():
            song = await session.get(Song, uuid.UUID(str(song_id)))
            if song is None:
                return None
            song.doc = SongDoc.model_validate({**song.doc.model_dump(), **fields})
            return song.doc

    async def delete(self, song_id: str | uuid.UUID) -> None:
        async with self.sessions() as session, session.begin():
            song = await session.get(Song, uuid.UUID(str(song_id)))
            if song is not None:
                await session.delete(song)

    async def all_songs(self) -> list[Song]:
        """Every song, oldest first."""
        async with self.sessions() as session:
            return list((await session.execute(select(Song).order_by(Song.created_at))).scalars())

    async def songs_with_status(self, *statuses: str) -> list[Song]:
        """Songs in any of ``statuses``, oldest first."""
        async with self.sessions() as session:
            query = select(Song).where(Song.status.in_(statuses)).order_by(Song.created_at)
            return list((await session.execute(query)).scalars())

    async def search(
        self,
        *,
        q: str | None = None,
        artist: str | None = None,
        title: str | None = None,
        status: str | None = None,
        source_ref: str | None = None,
        sort: Sort = "newest",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Song], int]:
        """Matching songs (one page) and how many match in total. Text filters are case-insensitive substrings."""
        title_col = Song.doc["title"].astext
        artist_col = Song.doc["artist"].astext
        query = select(Song)
        if q:
            pattern = f"%{q.lower()}%"
            query = query.where(func.lower(title_col).like(pattern) | func.lower(artist_col).like(pattern))
        if artist:
            query = query.where(func.lower(artist_col).like(f"%{artist.lower()}%"))
        if title:
            query = query.where(func.lower(title_col).like(f"%{title.lower()}%"))
        if status:
            query = query.where(Song.status == status)
        if source_ref:
            query = query.where(Song.source_ref == source_ref)
        order = {
            "newest": Song.created_at.desc(),
            "oldest": Song.created_at.asc(),
            "title": func.lower(title_col).asc(),
            "artist": func.lower(artist_col).asc(),
        }[sort]
        limit = min(max(limit, 1), MAX_PAGE_SIZE)
        async with self.sessions() as session:
            total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
            rows = (await session.execute(query.order_by(order, Song.song_id).limit(limit).offset(max(offset, 0)))).scalars()
            return list(rows), total
