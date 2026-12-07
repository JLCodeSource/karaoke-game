"""In-memory stand-ins for MinIO, Redpanda and the catalog used by the karaoke_app unit tests."""

import uuid
from datetime import UTC, datetime

from minio.error import S3Error
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from urllib3 import HTTPResponse

from catalog import Song, SongDoc, SongStatus
from shared.config import AUDIO_COMMANDS_TOPIC
from shared.schemas.audio_command import AudioProcessingCommand


def _s3_error(code: str, message: str, bucket_name: str) -> S3Error:
    return S3Error(
        response=HTTPResponse(status=404),
        code=code,
        message=message,
        resource=None,
        request_id=None,
        host_id=None,
        bucket_name=bucket_name,
    )


class FakeStorage:
    """Just enough of MinioClient, in memory."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.content_types: dict[tuple[str, str], str] = {}
        self.buckets: set[str] = set()

    async def put_bytes(self, bucket_name: str, object_key: str, data: bytes, content_type: str = "") -> None:
        self.buckets.add(bucket_name)
        self.objects[(bucket_name, object_key)] = data
        self.content_types[(bucket_name, object_key)] = content_type

    async def get_object(self, bucket_name: str, object_key: str) -> bytes:
        if (bucket_name, object_key) not in self.objects:  # like MinIO
            missing = _s3_error("NoSuchKey", "The specified key does not exist.", bucket_name)
            raise missing
        return self.objects[(bucket_name, object_key)]

    async def object_exists(self, bucket_name: str, object_key: str) -> bool:
        return (bucket_name, object_key) in self.objects

    async def delete_object(self, bucket_name: str, object_key: str) -> None:
        self.objects.pop((bucket_name, object_key), None)
        self.content_types.pop((bucket_name, object_key), None)

    async def list_objects(self, bucket_name: str) -> list[str | None]:
        if bucket_name not in self.buckets:  # like MinIO: buckets appear with their first object
            missing = _s3_error("NoSuchBucket", "The specified bucket does not exist", bucket_name)
            raise missing
        return [key for (bucket, key) in self.objects if bucket == bucket_name]


class FakePublisher:
    def __init__(self) -> None:
        self.sent: list[tuple[str, BaseModel, str]] = []  # (topic, message, key)
        self.fail = False

    async def publish(self, topic: str, message: BaseModel, key: str) -> None:
        if self.fail:
            msg = "broker unavailable"
            raise RuntimeError(msg)
        self.sent.append((topic, message.model_copy(deep=True), key))

    def commands(self, topic: str = AUDIO_COMMANDS_TOPIC) -> list[AudioProcessingCommand]:
        """The audio processing commands sent to ``topic``, in order."""
        return [m for t, m, _ in self.sent if t == topic and isinstance(m, AudioProcessingCommand)]


class FakeCatalog:
    """
    The catalog in memory, holding real ``Song`` rows (not saved anywhere), so it has the real catalog's types.

    Implements ``catalog.CatalogStore`` (mypy checks it wherever one is passed). Duplicate source_refs raise
    IntegrityError like Postgres.
    """

    def __init__(self) -> None:
        self.songs: dict[str, Song] = {}

    async def add(
        self,
        song_id: str | uuid.UUID,
        doc: SongDoc,
        *,
        source_ref: str | None = None,
        status: SongStatus = "queued",
        created_at: datetime | None = None,
    ) -> Song:
        if str(song_id) in self.songs or (source_ref and any(s.source_ref == source_ref for s in self.songs.values())):
            statement = "INSERT"
            raise IntegrityError(statement, {}, Exception("duplicate"))
        row = Song(
            song_id=uuid.UUID(str(song_id)),
            doc=doc,
            source_ref=source_ref,
            status=status,
            created_at=created_at or datetime.now(UTC),
        )
        self.songs[str(song_id)] = row
        return row

    async def get(self, song_id: str | uuid.UUID) -> Song | None:
        return self.songs.get(str(song_id))

    async def get_by_source_ref(self, source_ref: str) -> Song | None:
        return next((s for s in self.songs.values() if s.source_ref == source_ref), None)

    async def delete(self, song_id: str | uuid.UUID) -> None:
        self.songs.pop(str(song_id), None)

    async def set_status(self, song_id: str | uuid.UUID, status: SongStatus) -> bool:
        row = self.songs.get(str(song_id))
        if row is None:
            return False
        row.status = status
        return True

    async def update_doc(self, song_id: str | uuid.UUID, **fields: object) -> SongDoc | None:
        row = self.songs.get(str(song_id))
        if row is None:
            return None
        row.doc = row.doc.model_copy(update=fields)
        return row.doc

    async def all_songs(self) -> list[Song]:
        return list(self.songs.values())

    async def songs_with_status(self, *statuses: str) -> list[Song]:
        return [s for s in self.songs.values() if s.status in statuses]


class FakeClock:
    """A clock a test sets by hand: pass it where code takes ``clock=`` and move ``now`` on."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now
