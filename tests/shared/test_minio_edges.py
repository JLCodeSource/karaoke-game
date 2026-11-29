"""Characterisation: MinioClient's configuration and failure edges, on the real MinIO of shared/testing/servers.py."""

import os
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from minio.error import S3Error

from shared.testing.servers import MinioServer
from shared.utils.minio import MinioClient

if TYPE_CHECKING:
    from minio import Minio


@pytest.fixture
def bucket(minio_storage: MinioClient) -> Iterator[str]:
    name = f"edge-{uuid.uuid4().hex[:10]}"
    yield name
    if minio_storage.client.bucket_exists(name):
        for obj in minio_storage.client.list_objects(name, recursive=True):
            minio_storage.client.remove_object(name, obj.object_name or "")
        minio_storage.client.remove_bucket(name)


@pytest.mark.parametrize("missing", ["MINIO_ENDPOINT", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY"])
def test_a_missing_setting_ends_the_process(missing: str, minio: MinioServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MINIO_ENDPOINT", minio.endpoint)
    monkeypatch.setenv("MINIO_ACCESS_KEY", minio.access_key)
    monkeypatch.setenv("MINIO_SECRET_KEY", minio.secret_key)
    monkeypatch.delenv(missing)
    with pytest.raises(SystemExit) as stopped:
        MinioClient()
    assert stopped.value.code == 1


@pytest.mark.parametrize(("setting", "expected"), [("true", True), (" TRUE ", True), ("yes", False), ("", False)])
def test_secure_follows_minio_secure(
    *, setting: str, expected: bool, minio: MinioServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MINIO_SECURE", setting)
    client = MinioClient(minio.endpoint, minio.access_key, minio.secret_key)
    assert client.secure is expected


def test_an_explicit_secure_beats_the_environment(minio: MinioServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MINIO_SECURE", "true")
    assert MinioClient(minio.endpoint, minio.access_key, minio.secret_key, secure=False).secure is False


@pytest.mark.asyncio
async def test_object_exists_does_not_hide_a_refused_login(minio: MinioServer, bucket: str) -> None:
    wrong = MinioClient(minio.endpoint, minio.access_key, "not-the-secret")
    with pytest.raises(S3Error) as refused:
        await wrong.object_exists(bucket, "x")
    assert refused.value.code in ("SignatureDoesNotMatch", "AccessDenied", "InvalidAccessKeyId")


@pytest.mark.asyncio
async def test_object_exists_is_false_for_a_missing_key_and_true_for_a_stored_one(
    minio_storage: MinioClient, bucket: str
) -> None:
    assert await minio_storage.object_exists(bucket, "a.txt") is False
    await minio_storage.put_bytes(bucket, "a.txt", b"hello")
    assert await minio_storage.object_exists(bucket, "a.txt") is True


@pytest.mark.asyncio
async def test_metadata_of_an_uploaded_file_comes_back_without_the_prefix(minio_storage: MinioClient, bucket: str) -> None:
    fd, path = tempfile.mkstemp()
    with os.fdopen(fd, "wb") as out:
        out.write(b"data")
    try:
        await minio_storage.upload_file(bucket, "m.bin", path, metadata={"title": "la la"})
    finally:
        Path(path).unlink()
    assert await minio_storage.get_object_metadata(bucket, "m.bin") == {"title": "la la"}


@pytest.mark.asyncio
async def test_metadata_of_an_object_with_none_is_empty(minio_storage: MinioClient, bucket: str) -> None:
    await minio_storage.put_bytes(bucket, "plain", b"x")
    assert await minio_storage.get_object_metadata(bucket, "plain") == {}


@pytest.mark.asyncio
async def test_metadata_is_empty_when_the_server_reports_none(minio_storage: MinioClient) -> None:
    stat = SimpleNamespace(metadata=None)
    minio_storage.client = cast(
        "Minio", SimpleNamespace(bucket_exists=lambda _name: True, stat_object=lambda *_args, **_kw: stat)
    )
    assert await minio_storage.get_object_metadata("any", "key") == {}


@pytest.mark.asyncio
async def test_metadata_ignores_headers_that_are_not_user_metadata(minio_storage: MinioClient) -> None:
    stat = SimpleNamespace(metadata={"Content-Type": "text/plain", "x-amz-meta-title": "t"})
    minio_storage.client = cast(
        "Minio", SimpleNamespace(bucket_exists=lambda _name: True, stat_object=lambda *_args, **_kw: stat)
    )
    assert await minio_storage.get_object_metadata("any", "key") == {"title": "t"}
