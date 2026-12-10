"""The music index in Postgres: the folders the host added, and one row per song file found in them.

Paths are stored relative (a folder's to the mounted music root, a file's to its folder); nothing here touches the disk.
A scan replaces what it read and keeps what the game learned about a file since (the song it became, pitch found).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import Literal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import UUID, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from catalog import Base
from lookups import LyricsFound
from music_scan import MusicFile
from placeholder_names import has_placeholder_name

ScanStatus = Literal["never", "scanning", "done", "failed"]
MAX_PAGE_SIZE = 200
UPSERT_BATCH = 500
LRCLIB_SOURCE = "lrclib"  # a file's lyrics_source when its timed lyrics came from LRCLIB
LOOKUP_AGAIN_AFTER = timedelta(days=7)  # LRCLIB is asked about a file without timed lyrics this seldom


class FolderExistsError(ValueError):
    """The folder is already in the list."""


class MusicFolder(Base):
    __tablename__ = "music_folders"

    folder_id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    path: Mapped[str] = mapped_column(Text, unique=True)
    label: Mapped[str] = mapped_column(String(200))
    added_by: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scan_status: Mapped[ScanStatus] = mapped_column(String(16), server_default="never")


class MusicFileRow(Base):
    __tablename__ = "music_files"
    __table_args__ = (UniqueConstraint("folder_id", "path", name="uq_music_files_folder_path"),)

    file_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    folder_id: Mapped[int] = mapped_column(ForeignKey("music_folders.folder_id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(BigInteger)
    mtime_ns: Mapped[int] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(Text)
    artist: Mapped[str | None] = mapped_column(Text)
    album: Mapped[str | None] = mapped_column(Text)
    duration: Mapped[float | None] = mapped_column(Float)
    lyrics_found: Mapped[bool] = mapped_column(Boolean, server_default="false")
    lyrics_kind: Mapped[str | None] = mapped_column(String(8))
    lyrics_source: Mapped[str | None] = mapped_column(String(16))
    art_from: Mapped[str | None] = mapped_column(String(16))
    has_word_timing: Mapped[bool] = mapped_column(Boolean, server_default="false")
    has_pitch: Mapped[bool] = mapped_column(Boolean, server_default="false")
    lrclib_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    song_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), ForeignKey("songs.song_id", ondelete="SET NULL"))
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    name_unknown: Mapped[bool] = mapped_column(Boolean, server_default="false")  # the tags hold a placeholder
    chosen_title: Mapped[str | None] = mapped_column(Text)  # what a host chose; a scan leaves these two alone
    chosen_artist: Mapped[str | None] = mapped_column(Text)
    online_cover: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)  # found by a lookup (art_from "online")
    renamed_from: Mapped[str | None] = mapped_column(Text)  # the file's name before the game renamed it (for undo)


SHOWN_TITLE = func.coalesce(MusicFileRow.chosen_title, MusicFileRow.title)  # what listings show and search reads
SHOWN_ARTIST = func.coalesce(MusicFileRow.chosen_artist, MusicFileRow.artist)


@dataclass(frozen=True)
class FolderInfo:
    folder_id: int
    path: str
    label: str
    added_by: str
    created_at: datetime
    last_scan_at: datetime | None
    scan_status: ScanStatus
    file_count: int


@dataclass(frozen=True)
class IndexedFile:
    file_id: int
    folder_id: int
    path: str
    title: str
    artist: str | None
    album: str | None
    duration: float | None
    lyrics_found: bool
    lyrics_kind: str | None
    lyrics_source: str | None
    art_from: str | None
    has_word_timing: bool
    has_pitch: bool
    song_id: str | None
    folder_path: str  # the folder's path, relative to the music root
    name_unknown: bool = False  # the tags hold a placeholder and no name was chosen
    renamed_from: str | None = None  # the file's name before the game renamed it

    @property
    def root_path(self) -> str:
        """The file's path relative to the music root (what the path-based routes take)."""
        return (PurePosixPath(self.folder_path) / self.path).as_posix()


@dataclass(frozen=True)
class FilePage:
    total: int
    files: list[IndexedFile]


def _folder_info(row: MusicFolder, file_count: int) -> FolderInfo:
    return FolderInfo(
        row.folder_id,
        row.path,
        row.label,
        row.added_by,
        row.created_at,
        row.last_scan_at,
        row.scan_status,
        file_count,
    )


def _indexed(row: MusicFileRow, folder_path: str) -> IndexedFile:
    return IndexedFile(
        file_id=row.file_id,
        folder_id=row.folder_id,
        path=row.path,
        title=row.chosen_title or row.title,
        artist=row.chosen_artist or row.artist,
        album=row.album,
        duration=row.duration,
        lyrics_found=row.lyrics_found,
        lyrics_kind=row.lyrics_kind,
        lyrics_source=row.lyrics_source,
        art_from=row.art_from,
        has_word_timing=row.has_word_timing,
        has_pitch=row.has_pitch,
        song_id=row.song_id,
        folder_path=folder_path,
        name_unknown=row.name_unknown and row.chosen_title is None,
        renamed_from=row.renamed_from,
    )


def _values(folder_id: int, file: MusicFile, mtime_ns: int) -> dict[str, object]:
    return {
        "folder_id": folder_id,
        "path": file.path,
        "size": file.size,
        "mtime_ns": mtime_ns,
        "title": file.title,
        "artist": file.artist,
        "album": file.album,
        "duration": file.duration,
        "lyrics_found": file.lyrics is not None,
        "lyrics_kind": file.lyrics,
        "lyrics_source": file.lyrics_from,
        "art_from": file.art_from,
        "has_word_timing": file.has_word_timing,
        "has_pitch": file.has_pitch,
        "name_unknown": has_placeholder_name(file.title, file.artist),
        "lrclib_checked_at": None,  # a changed file is looked up afresh
        "online_cover": None,
    }


class MusicLibrary:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def add_folder(self, path: str, label: str, added_by: str) -> FolderInfo:
        """Add a folder (its path relative to the music root); FolderExistsError if it is already there."""
        row = MusicFolder(path=path, label=label, added_by=added_by)
        try:
            async with self.sessions() as session, session.begin():
                session.add(row)
                await session.flush()
                await session.refresh(row)  # the server's defaults: created_at, scan_status
        except IntegrityError as err:
            raise FolderExistsError(path) from err
        return _folder_info(row, 0)

    async def folders(self) -> list[FolderInfo]:
        return await self._folders()

    async def folder(self, folder_id: int) -> FolderInfo | None:
        found = await self._folders(folder_id)
        return found[0] if found else None

    async def _folders(self, folder_id: int | None = None) -> list[FolderInfo]:
        counts = select(MusicFileRow.folder_id, func.count().label("n")).group_by(MusicFileRow.folder_id).subquery("counts")
        query = (
            select(MusicFolder, func.coalesce(counts.c.n, 0))
            .outerjoin(counts, counts.c.folder_id == MusicFolder.folder_id)
            .order_by(func.lower(MusicFolder.label), MusicFolder.folder_id)
        )
        if folder_id is not None:
            query = query.where(MusicFolder.folder_id == folder_id)
        async with self.sessions() as session:
            return [_folder_info(f, n) for f, n in (await session.execute(query)).all()]

    async def remove_folder(self, folder_id: int) -> bool:
        """Forget a folder and its files; False if there was no such folder. Nothing on disk is touched."""
        async with self.sessions() as session, session.begin():
            result = await session.execute(delete(MusicFolder).where(MusicFolder.folder_id == folder_id))
            return bool(result.rowcount)  # type: ignore[attr-defined]

    async def set_scan_status(self, folder_id: int, status: ScanStatus) -> None:
        values: dict[str, object] = {"scan_status": status}
        if status == "done":
            values["last_scan_at"] = func.now()
        async with self.sessions() as session, session.begin():
            await session.execute(update(MusicFolder).where(MusicFolder.folder_id == folder_id).values(**values))

    async def reset_interrupted_scans(self) -> None:
        """A scan that was running when the app stopped did not finish."""
        async with self.sessions() as session, session.begin():
            await session.execute(
                update(MusicFolder).where(MusicFolder.scan_status == "scanning").values(scan_status="failed")
            )

    async def known_files(self, folder_id: int) -> dict[str, tuple[int, int]]:
        """path -> (size, mtime_ns) of what the index holds for the folder."""
        query = select(MusicFileRow.path, MusicFileRow.size, MusicFileRow.mtime_ns).where(MusicFileRow.folder_id == folder_id)
        async with self.sessions() as session:
            return {path: (size, mtime) for path, size, mtime in (await session.execute(query)).all()}

    async def apply_scan(
        self, folder_id: int, changed: list[tuple[MusicFile, int]], unchanged: list[str], gone: list[str]
    ) -> None:
        """Store what a scan read, mark what it saw again, and drop what went, all or nothing."""
        async with self.sessions() as session, session.begin():
            for start in range(0, len(changed), UPSERT_BATCH):  # one statement for many rows: a big folder is thousands
                rows = [_values(folder_id, file, mtime_ns) for file, mtime_ns in changed[start : start + UPSERT_BATCH]]
                stmt = insert(MusicFileRow).values(rows)
                changes = {k: stmt.excluded[k] for k in rows[0] if k not in ("folder_id", "path")}
                await session.execute(
                    stmt.on_conflict_do_update(
                        constraint="uq_music_files_folder_path", set_={**changes, "seen_at": func.now()}
                    )
                )
            if unchanged:
                await session.execute(
                    update(MusicFileRow)
                    .where(MusicFileRow.folder_id == folder_id, MusicFileRow.path.in_(unchanged))
                    .values(seen_at=func.now())
                )
            if gone:
                await session.execute(
                    delete(MusicFileRow).where(MusicFileRow.folder_id == folder_id, MusicFileRow.path.in_(gone))
                )

    async def search(
        self,
        *,
        folder_id: int | None = None,
        q: str | None = None,
        imported: bool | None = None,
        has_lyrics: bool | None = None,
        has_word_timing: bool | None = None,
        has_pitch: bool | None = None,
        name_unknown: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> FilePage:
        """One page of files (by artist, album, path); every word of ``q`` must be in the title, artist, album or path."""
        where = []
        if folder_id is not None:
            where.append(MusicFileRow.folder_id == folder_id)
        haystack = func.lower(func.concat_ws(" ", SHOWN_TITLE, SHOWN_ARTIST, MusicFileRow.album, MusicFileRow.path))
        where.extend(haystack.contains(word, autoescape=True) for word in (q or "").casefold().split())
        if imported is not None:
            where.append(MusicFileRow.song_id.is_not(None) if imported else MusicFileRow.song_id.is_(None))
        if has_lyrics is not None:
            where.append(MusicFileRow.lyrics_found.is_(has_lyrics))
        if has_word_timing is not None:
            where.append(MusicFileRow.has_word_timing.is_(has_word_timing))
        if has_pitch is not None:
            where.append(MusicFileRow.has_pitch.is_(has_pitch))
        if name_unknown is not None:
            unknown = MusicFileRow.name_unknown.is_(True) & MusicFileRow.chosen_title.is_(None)
            where.append(unknown if name_unknown else ~unknown)
        order = (
            func.lower(func.coalesce(SHOWN_ARTIST, "")),
            func.lower(func.coalesce(MusicFileRow.album, "")),
            func.lower(MusicFileRow.path),
            MusicFileRow.file_id,
        )
        page = (
            select(MusicFileRow, MusicFolder.path)
            .join(MusicFolder, MusicFolder.folder_id == MusicFileRow.folder_id)
            .where(*where)
            .order_by(*order)
            .limit(min(limit, MAX_PAGE_SIZE))
            .offset(offset)
        )
        async with self.sessions() as session:
            total = (await session.execute(select(func.count()).select_from(MusicFileRow).where(*where))).scalar_one()
            return FilePage(total, [_indexed(row, folder) for row, folder in (await session.execute(page)).all()])

    async def files(self, ids: list[int]) -> list[IndexedFile]:
        """The indexed files with these ids."""
        query = (
            select(MusicFileRow, MusicFolder.path)
            .join(MusicFolder, MusicFolder.folder_id == MusicFileRow.folder_id)
            .where(MusicFileRow.file_id.in_(ids))
            .order_by(MusicFileRow.file_id)
        )
        async with self.sessions() as session:
            return [_indexed(row, folder) for row, folder in (await session.execute(query)).all()]

    async def set_name(self, file_id: int, title: str, artist: str) -> None:
        """Keep the title and artist a host chose for a file; a rescan does not replace them."""
        await self._update_file(file_id, chosen_title=title, chosen_artist=artist)

    async def rename_file(self, file_id: int, new_path: str, renamed_from: str | None) -> None:
        """The file now has another name in its folder (``renamed_from``: its name before, None after an undo)."""
        await self._update_file(file_id, path=new_path, renamed_from=renamed_from)

    async def _update_file(self, file_id: int, **values: object) -> None:
        """Change some columns of one file's row."""
        async with self.sessions() as session, session.begin():
            await session.execute(update(MusicFileRow).where(MusicFileRow.file_id == file_id).values(**values))

    async def mark_imported(self, file_id: int, song_id: str) -> None:
        await self._update_file(file_id, song_id=song_id)

    async def online_cover(self, file_id: int) -> bytes | None:
        """The cover a lookup found for a file that has none of its own."""
        async with self.sessions() as session:
            query = select(MusicFileRow.online_cover).where(MusicFileRow.file_id == file_id)
            return (await session.execute(query)).scalar_one_or_none()

    async def online_cover_at(self, root_path: str) -> bytes | None:
        """``online_cover`` for the file at this path of the music root."""
        in_root = (MusicFolder.path == ".") & (MusicFileRow.path == root_path)
        below = func.concat(MusicFolder.path, "/", MusicFileRow.path) == root_path
        query = (
            select(MusicFileRow.online_cover)
            .join(MusicFolder, MusicFolder.folder_id == MusicFileRow.folder_id)
            .where(in_root | below, MusicFileRow.online_cover.is_not(None))
            .limit(1)
        )
        async with self.sessions() as session:
            return (await session.execute(query)).scalar_one_or_none()

    async def record_art(self, file_id: int, cover: bytes | None, album: str | None) -> None:
        """Keep the cover and album a lookup found for a file that lacks them."""
        values: dict[str, object] = {}
        if cover is not None:
            values |= {"online_cover": cover, "art_from": "online"}
        if album:
            values["album"] = func.coalesce(MusicFileRow.album, album)
        if values:
            await self._update_file(file_id, **values)

    async def due_for_lookup(self, folder_id: int | None, limit: int) -> tuple[list[IndexedFile], int]:
        """Up to ``limit`` files with no timed lyrics that LRCLIB has not been asked about lately, and how many there are."""
        where = [
            MusicFileRow.lyrics_kind.is_distinct_from("synced"),
            (MusicFileRow.lrclib_checked_at.is_(None)) | (MusicFileRow.lrclib_checked_at < func.now() - LOOKUP_AGAIN_AFTER),
        ]
        if folder_id is not None:
            where.append(MusicFileRow.folder_id == folder_id)
        query = (
            select(MusicFileRow, MusicFolder.path)
            .join(MusicFolder, MusicFolder.folder_id == MusicFileRow.folder_id)
            .where(*where)
            .order_by(MusicFileRow.file_id)
            .limit(limit)
        )
        async with self.sessions() as session:
            total = (await session.execute(select(func.count()).select_from(MusicFileRow).where(*where))).scalar_one()
            return [_indexed(row, folder) for row, folder in (await session.execute(query)).all()], total

    async def record_lookup(self, file_id: int, lyrics: LyricsFound | None) -> int:
        """Remember that LRCLIB was asked about the file; 1 if its timed lyrics (and word timing) were kept, else 0."""
        values: dict[str, object] = {"lrclib_checked_at": func.now()}
        timed = lyrics is not None and lyrics.kind == "synced"
        if lyrics is not None and timed:
            values |= {
                "lyrics_found": True,
                "lyrics_kind": "synced",
                "lyrics_source": LRCLIB_SOURCE,
                "has_word_timing": bool(lyrics.word_lines),
            }
        await self._update_file(file_id, **values)
        return int(timed)
