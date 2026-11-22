"""In-memory stand-ins for MinIO and Redpanda used by the karaoke_app tests."""

import json
from typing import Any

from minio.error import S3Error
from pydantic import BaseModel
from urllib3 import HTTPResponse


class FakeStorage:
    """Just enough of MinioClient, in memory."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.buckets: set[str] = set()

    async def put_bytes(self, bucket_name: str, object_key: str, data: bytes, content_type: str = "") -> None:  # noqa: ARG002
        self.buckets.add(bucket_name)
        self.objects[(bucket_name, object_key)] = data

    async def get_object(self, bucket_name: str, object_key: str) -> bytes:
        return self.objects[(bucket_name, object_key)]

    async def object_exists(self, bucket_name: str, object_key: str) -> bool:
        return (bucket_name, object_key) in self.objects

    async def delete_object(self, bucket_name: str, object_key: str) -> None:
        self.objects.pop((bucket_name, object_key), None)

    async def list_objects(self, bucket_name: str) -> list[str | None]:
        if bucket_name not in self.buckets:  # like MinIO: buckets appear with their first object
            raise S3Error(
                response=HTTPResponse(status=404),
                code="NoSuchBucket",
                message="The specified bucket does not exist",
                resource=None,
                request_id=None,
                host_id=None,
                bucket_name=bucket_name,
            )
        return [key for (bucket, key) in self.objects if bucket == bucket_name]


class FakePublisher:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any], str]] = []
        self.fail = False

    async def publish(self, topic: str, message: BaseModel, key: str) -> None:
        if self.fail:
            msg = "broker unavailable"
            raise RuntimeError(msg)
        self.sent.append((topic, json.loads(message.model_dump_json()), key))


class FakeCatalog:
    """The parts of catalog.Catalog the API uses, in memory. Duplicate source_refs raise IntegrityError like Postgres."""

    def __init__(self) -> None:
        from types import SimpleNamespace

        self._row = SimpleNamespace
        self.songs: dict[str, Any] = {}

    async def add(self, song_id: Any, doc: Any, *, source_ref: str | None = None, status: str = "queued", **_: Any) -> Any:
        from sqlalchemy.exc import IntegrityError

        if str(song_id) in self.songs or (source_ref and any(s.source_ref == source_ref for s in self.songs.values())):
            statement = "INSERT"
            raise IntegrityError(statement, {}, Exception("duplicate"))
        row = self._row(song_id=song_id, doc=doc, source_ref=source_ref, status=status)
        self.songs[str(song_id)] = row
        return row

    async def get(self, song_id: Any) -> Any:
        return self.songs.get(str(song_id))

    async def get_by_source_ref(self, source_ref: str) -> Any:
        return next((s for s in self.songs.values() if s.source_ref == source_ref), None)

    async def delete(self, song_id: Any) -> None:
        self.songs.pop(str(song_id), None)

    async def set_status(self, song_id: Any, status: str) -> bool:
        row = self.songs.get(str(song_id))
        if row is None:
            return False
        row.status = status
        return True

    async def update_doc(self, song_id: Any, **fields: Any) -> Any:
        row = self.songs.get(str(song_id))
        if row is None:
            return None
        row.doc = row.doc.model_copy(update=fields)
        return row.doc

    async def all_songs(self) -> list[Any]:
        return list(self.songs.values())

    async def songs_with_status(self, *statuses: str) -> list[Any]:
        return [s for s in self.songs.values() if s.status in statuses]
