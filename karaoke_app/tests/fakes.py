"""In-memory stand-ins for MinIO and Redpanda used by the karaoke_app tests."""

import json
from typing import Any

from pydantic import BaseModel


class FakeStorage:
    """Just enough of MinioClient, in memory."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    async def put_bytes(self, bucket_name: str, object_key: str, data: bytes, content_type: str = "") -> None:  # noqa: ARG002
        self.objects[(bucket_name, object_key)] = data

    async def get_object(self, bucket_name: str, object_key: str) -> bytes:
        return self.objects[(bucket_name, object_key)]

    async def object_exists(self, bucket_name: str, object_key: str) -> bool:
        return (bucket_name, object_key) in self.objects

    async def delete_object(self, bucket_name: str, object_key: str) -> None:
        self.objects.pop((bucket_name, object_key), None)

    async def list_objects(self, bucket_name: str) -> list[str | None]:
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
