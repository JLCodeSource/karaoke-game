"""
The shared singing queue in Postgres: one row per turn, a song plus who sings it (nobody named = open to anyone).

Turns are ``waiting`` in ``position`` order, one may be ``singing``, and finished ones are ``done``. Every change bumps
an in-process version number and wakes anyone waiting for it, which is how the queue's event stream tells every open
screen to refresh. (One API process; several would need Postgres LISTEN/NOTIFY instead.)
"""

import asyncio
import contextlib
import math
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, String, func, select, update
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from catalog import Base, Song
from players import PlayerInfo
from queue_rules import clean_singers, fair_index, same_owner

OFFER_SECONDS = 30  # how long after a turn starts another phone may join it
DUET_SINGERS = 2  # one for each of the two mics


class QueueEntry(Base):
    __tablename__ = "queue_entries"

    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    song_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("songs.song_id", ondelete="CASCADE"), index=True)
    singers: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # the player who queued the turn signed in, with their own name among its singers: their result goes to their account
    player_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("players.player_id", ondelete="SET NULL", name="fk_queue_entries_player"), nullable=True
    )
    position: Mapped[float] = mapped_column(Float)
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # its result was saved
    status: Mapped[str] = mapped_column(String(8), default="waiting", index=True)
    added_by: Mapped[str | None] = mapped_column(String(80))  # who queued it: their own to move or remove
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


@dataclass(frozen=True)
class Turn:
    entry_id: str
    song_id: str
    title: str
    artist: str | None
    singers: list[str]
    status: str
    added_by: str | None = None  # who queued it (never sent to pages: the routes say "mine" instead)
    has_account: bool = False  # a signed-in singer queued it for themself: its result and video go to their account
    duet_seconds: int | None = None  # how long another phone may still join it as a duet
    takeover_seconds: int | None = None  # how long another phone may still ask to take it over
    takeover_by: str | None = None  # who is asking (the routes tell only the queuer and hosts)


@dataclass(frozen=True)
class Asking:
    """A take-over waiting for the queuer's answer: the new singer, their account if signed in, and their browser."""

    name: str
    player_id: str | None
    added_by: str | None


class UnknownTurnError(LookupError):
    pass


class NoPlaceError(ValueError):
    """Not a turn that can be joined: not being sung, open to anyone, full, already joined, or too late."""


class NothingAskedError(ValueError):
    """No take-over is waiting for an answer on this turn."""


class UnknownSongError(LookupError):
    pass


class SongNotReadyError(ValueError):
    pass


class NotYourTurnError(PermissionError):
    """A guest tried to move or remove a turn someone else queued: only hosts manage anyone's."""


def _turn(entry: QueueEntry, song: Song) -> Turn:
    return Turn(
        entry_id=str(entry.entry_id),
        song_id=str(entry.song_id),
        title=song.doc.title,
        artist=song.doc.artist,
        singers=list(entry.singers),
        status=entry.status,
        added_by=entry.added_by,
        has_account=entry.player_id is not None,
    )


def _check_owner(entry: QueueEntry, owner: str | None) -> None:
    """A guest (``owner`` given) may change only a turn they added; a host (no owner) any turn."""
    if owner is not None and not same_owner(entry.added_by, owner):
        raise NotYourTurnError(str(entry.entry_id))


async def _entry(session: AsyncSession, entry_id: str, *, lock: bool = False) -> QueueEntry | None:
    """The turn with this id; None when there is none, an id that is not a UUID included."""
    try:
        key = uuid.UUID(entry_id)
    except ValueError:
        return None
    return await session.get(QueueEntry, key, with_for_update=lock)


async def _song_of(session: AsyncSession, entry: QueueEntry) -> Song:
    song = await session.get(Song, entry.song_id)
    if song is None:  # cannot happen: deleting a song deletes its queue entries (ON DELETE CASCADE)
        msg = f"queue entry {entry.entry_id} has no song"
        raise RuntimeError(msg)
    return song


class SingingQueue:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions
        self.version = 0
        self._changed = asyncio.Condition()
        self._started: dict[str, float] = {}  # when the turn being sung started (monotonic); gone after a restart

        self._asking: dict[str, Asking] = {}

    def _offer_seconds(self, entry: QueueEntry) -> int | None:
        """How long the turn being sung is still open to other phones; a turn for anyone never is."""
        started = self._started.get(str(entry.entry_id))
        if entry.status != "singing" or started is None or not entry.singers:
            return None
        left = math.ceil(started + OFFER_SECONDS - time.monotonic())
        return left if left > 0 else None

    def _duet_seconds(self, entry: QueueEntry) -> int | None:
        return self._offer_seconds(entry) if len(entry.singers) < DUET_SINGERS else None

    def _now(self, entry: QueueEntry, song: Song) -> Turn:
        """The turn with what other phones may do with it at this moment."""
        asking = self._asking.get(str(entry.entry_id)) if entry.status == "singing" else None
        return replace(
            _turn(entry, song),
            duet_seconds=self._duet_seconds(entry),
            takeover_seconds=self._offer_seconds(entry),
            takeover_by=asking.name if asking else None,
        )

    async def ask_takeover(self, entry_id: str, asking: Asking) -> Turn:
        """Ask for the turn being sung; the queuer answers (answer_takeover)."""
        async with self.sessions() as session:
            entry = await _entry(session, entry_id)
            if entry is None:
                raise UnknownTurnError(entry_id)
            if (
                self._offer_seconds(entry) is None
                or entry_id in self._asking
                or same_owner(entry.added_by, asking.added_by)
                or asking.name.casefold() in (name.casefold() for name in entry.singers)
            ):
                raise NoPlaceError(entry_id)
            self._asking[entry_id] = asking
            turn = self._now(entry, await _song_of(session, entry))
        await self._bump()
        return turn

    async def answer_takeover(self, entry_id: str, *, accept: bool, owner: str | None = None) -> None:
        """The queuer's yes or no. ``owner`` as for move: only a turn they added, or any for a host."""
        async with self.sessions() as session, session.begin():
            entry = await _entry(session, entry_id, lock=True)
            if entry is None:
                raise UnknownTurnError(entry_id)
            _check_owner(entry, owner)
            asking = self._asking.pop(entry_id, None)
            if asking is None or entry.status != "singing":
                raise NothingAskedError(entry_id)
            if accept:
                entry.singers = [asking.name]
                entry.player_id = uuid.UUID(asking.player_id) if asking.player_id else None
                entry.added_by = asking.added_by
        await self._bump()

    async def _bump(self) -> None:
        async with self._changed:
            self.version += 1
            self._changed.notify_all()

    async def wait_for_change(self, seen: int, within: float) -> int:
        """The version once it differs from ``seen``, or after ``within`` seconds whatever it is then."""
        async with self._changed:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait_for(lambda: self.version != seen), within)
            return self.version

    async def _waiting(self, session: AsyncSession) -> list[QueueEntry]:
        query = select(QueueEntry).where(QueueEntry.status == "waiting").order_by(QueueEntry.position)
        return list((await session.execute(query)).scalars())

    async def turns(self) -> list[Turn]:
        """The turn being sung (if any), then the waiting turns in order."""
        query = (
            select(QueueEntry, Song)
            .join(Song, Song.song_id == QueueEntry.song_id)
            .where(QueueEntry.status.in_(("singing", "waiting")))
            .order_by((QueueEntry.status == "waiting").asc(), QueueEntry.position)
        )
        async with self.sessions() as session:
            return [self._now(entry, song) for entry, song in (await session.execute(query)).all()]

    async def add(
        self,
        song_id: str,
        singers: list[str],
        *,
        fair: bool = False,
        player: PlayerInfo | None = None,
        added_by: str | None = None,
    ) -> Turn:
        """Queue a turn at the end, or with ``fair`` where fair rotation puts it. Only finished songs can be queued.

        ``player`` is who queued it, when signed in: the turn is theirs too if their own name is among the singers (their
        result goes to their account). ``added_by`` is the browser that queued it, which may move or remove it.
        """
        names = clean_singers(singers)
        joined = player if player and player.name.casefold() in (name.casefold() for name in names) else None
        async with self.sessions() as session, session.begin():
            song = await session.get(Song, uuid.UUID(str(song_id)))
            if song is None:
                raise UnknownSongError(song_id)
            if song.status != "completed":
                raise SongNotReadyError(song.status)
            waiting = await self._waiting(session)
            index = fair_index([w.singers for w in waiting], names) if fair else len(waiting)
            before = waiting[index - 1].position if index > 0 else None
            after = waiting[index].position if index < len(waiting) else None
            if before is None:
                position = 1.0 if after is None else after - 1.0
            elif after is None:
                position = before + 1.0
            else:
                position = (before + after) / 2
            entry = QueueEntry(
                entry_id=uuid.uuid4(),
                song_id=song.song_id,
                singers=names,
                position=position,
                status="waiting",
                player_id=uuid.UUID(joined.player_id) if joined else None,
                added_by=added_by,
            )
            session.add(entry)
            turn = _turn(entry, song)
        await self._bump()
        return turn

    async def move(self, entry_id: str, by: int, *, owner: str | None = None) -> bool:
        """Swap a waiting turn with its neighbour (by=-1 earlier, by=1 later). False when there is no such turn.

        With ``owner`` (a guest), only a turn they added: NotYourTurnError otherwise. Without it (a host), any turn.
        """
        async with self.sessions() as session, session.begin():
            waiting = await self._waiting(session)
            ids = [str(w.entry_id) for w in waiting]
            if entry_id not in ids:
                return False
            i = ids.index(entry_id)
            _check_owner(waiting[i], owner)
            j = i + (1 if by > 0 else -1)
            if 0 <= j < len(waiting):
                waiting[i].position, waiting[j].position = waiting[j].position, waiting[i].position
        await self._bump()
        return True

    async def remove(self, entry_id: str, *, owner: str | None = None) -> bool:
        """Take a turn out (waiting or being sung). ``owner`` as for move."""
        async with self.sessions() as session, session.begin():
            entry = await _entry(session, entry_id)
            if entry is None or entry.status == "done":
                return False
            _check_owner(entry, owner)
            await session.delete(entry)
        await self._bump()
        return True

    async def next(self) -> Turn | None:
        """Finish the turn being sung and start the first waiting one; None when nobody is waiting."""
        async with self.sessions() as session, session.begin():
            await session.execute(update(QueueEntry).where(QueueEntry.status == "singing").values(status="done"))
            waiting = await self._waiting(session)
            turn = None
            if waiting:
                waiting[0].status = "singing"
                self._started = {str(waiting[0].entry_id): time.monotonic()}
                self._asking = {}
                turn = self._now(waiting[0], await _song_of(session, waiting[0]))
        await self._bump()
        return turn

    async def join(self, entry_id: str, name: str) -> Turn:
        """Add ``name`` to the turn being sung, as its second singer."""
        async with self.sessions() as session, session.begin():
            entry = await _entry(session, entry_id, lock=True)
            if entry is None:
                raise UnknownTurnError(entry_id)
            names = clean_singers([*entry.singers, name])
            if self._duet_seconds(entry) is None or len(names) == len(entry.singers):
                raise NoPlaceError(entry_id)
            entry.singers = names
            turn = self._now(entry, await _song_of(session, entry))
        await self._bump()
        return turn
