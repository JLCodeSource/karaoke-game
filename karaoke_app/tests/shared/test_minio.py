import os
import tempfile
import uuid
from collections.abc import Iterator

import pytest
from minio.error import S3Error  # type: ignore

from shared.utils.minio import MinioClient

OBJECT_CONTENT = b"Hello, MinIO!"


def gen_temp_suffix() -> str:
    return f"-temp-{uuid.uuid4().hex[:8]}"


@pytest.fixture(scope="module")
def temp_file() -> Iterator[str]:
    fd, path = tempfile.mkstemp()
    with os.fdopen(fd, "wb") as tmp:
        tmp.write(OBJECT_CONTENT)
    yield path
    os.remove(path)


@pytest.fixture(scope="module")
def empty_file() -> Iterator[str]:
    fd, path = tempfile.mkstemp()
    with os.fdopen(fd, "wb") as tmp:
        tmp.write(b"")
    yield path
    os.remove(path)


@pytest.fixture(scope="module")
def large_file() -> Iterator[str]:
    fd, path = tempfile.mkstemp()
    with os.fdopen(fd, "wb") as tmp:
        tmp.write(os.urandom(1024 * 1024))  # 1MB
    yield path
    os.remove(path)


pytestmark = pytest.mark.usefixtures("minio_env")  # the test server (tests/services.py)


@pytest.fixture(scope="module")
def minio_client(minio_env: object) -> MinioClient:  # noqa: ARG001 - MinioClient reads the environment it sets
    return MinioClient()


@pytest.mark.asyncio
async def test_create_bucket(minio_client: MinioClient) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    try:
        await minio_client.create_bucket(bucket_name)
        buckets = await minio_client.list_buckets()
        assert bucket_name in buckets
    finally:
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_upload_object(minio_client: MinioClient, temp_file: str) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"test-object{temp_suffix}.txt"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, temp_file)
        objects = await minio_client.list_objects(bucket_name)
        assert object_key in objects
    finally:
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_download_object(minio_client: MinioClient, temp_file: str) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"test-object{temp_suffix}.txt"
    download_path = temp_file + f".downloaded{temp_suffix}"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, temp_file)
        await minio_client.download_file(bucket_name, object_key, download_path)
        with open(download_path, "rb") as f:  # noqa: ASYNC230
            content = f.read()
        assert content == OBJECT_CONTENT
    finally:
        if os.path.exists(download_path):
            os.remove(download_path)
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_delete_object(minio_client: MinioClient) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"test-object{temp_suffix}.txt"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, __file__)
        await minio_client.delete_object(bucket_name, object_key)
        objects = await minio_client.list_objects(bucket_name)
        assert object_key not in objects
    finally:
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_upload_empty_object(minio_client: MinioClient, empty_file: str) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"empty-object{temp_suffix}.txt"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, empty_file)
        objects = await minio_client.list_objects(bucket_name)
        assert object_key in objects
    finally:
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_overwrite_object(minio_client: MinioClient, temp_file: str) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"test-object{temp_suffix}.txt"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, temp_file)
        await minio_client.upload_file(bucket_name, object_key, temp_file)  # Overwrite
        objects = await minio_client.list_objects(bucket_name)
        assert objects.count(object_key) == 1
    finally:
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_large_file_upload_download(minio_client: MinioClient, large_file: str) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"large-object{temp_suffix}.bin"
    download_path = large_file + f".downloaded{temp_suffix}"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, large_file)
        await minio_client.download_file(bucket_name, object_key, download_path)
        with open(download_path, "rb") as f:  # noqa: ASYNC230
            content = f.read()
        with open(large_file, "rb") as orig:  # noqa: ASYNC230
            orig_content = orig.read()
        assert content == orig_content
    finally:
        if os.path.exists(download_path):
            os.remove(download_path)
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_upload_and_download_integrity(minio_client: MinioClient, temp_file: str) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"test-object{temp_suffix}.txt"
    download_path = temp_file + f".downloaded{temp_suffix}"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, temp_file)
        await minio_client.download_file(bucket_name, object_key, download_path)
        with open(download_path, "rb") as f:  # noqa: ASYNC230
            content = f.read()
        assert content == OBJECT_CONTENT
    finally:
        if os.path.exists(download_path):
            os.remove(download_path)
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_cleanup_bucket(minio_client: MinioClient) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    try:
        await minio_client.create_bucket(bucket_name)
    finally:
        await minio_client.delete_bucket(bucket_name)
        buckets = await minio_client.list_buckets()
        assert bucket_name not in buckets


@pytest.mark.asyncio
async def test_list_buckets(minio_client: MinioClient) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    try:
        await minio_client.create_bucket(bucket_name)
        buckets = await minio_client.list_buckets()
        assert bucket_name in buckets
    finally:
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_list_objects(minio_client: MinioClient, temp_file: str) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"test-object{temp_suffix}.txt"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, temp_file)
        objects = await minio_client.list_objects(bucket_name)
        assert object_key in objects
    finally:
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_put_bytes_round_trip(minio_client: MinioClient) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"bytes-object{temp_suffix}.json"
    try:
        await minio_client.put_bytes(bucket_name, object_key, b'{"ok": true}', content_type="application/json")
        assert await minio_client.object_exists(bucket_name, object_key)
        assert await minio_client.get_object(bucket_name, object_key) == b'{"ok": true}'
    finally:
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_error_invalid_bucket(minio_client: MinioClient) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"nonexistent-bucket{temp_suffix}"
    with pytest.raises(S3Error):
        await minio_client.list_objects(bucket_name)


@pytest.mark.asyncio
async def test_error_invalid_object(minio_client: MinioClient) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"nonexistent-object{temp_suffix}.txt"
    try:
        await minio_client.create_bucket(bucket_name)
        with pytest.raises(S3Error), tempfile.NamedTemporaryFile() as tmp:
            await minio_client.download_file(bucket_name, object_key, tmp.name)
    finally:
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_upload_empty_file_edge_case(minio_client: MinioClient, empty_file: str) -> None:
    temp_suffix = gen_temp_suffix()
    bucket_name = f"test-bucket{temp_suffix}"
    object_key = f"empty-object{temp_suffix}.txt"
    try:
        await minio_client.create_bucket(bucket_name)
        await minio_client.upload_file(bucket_name, object_key, empty_file)
        objects = await minio_client.list_objects(bucket_name)
        assert object_key in objects
    finally:
        await minio_client.delete_object(bucket_name, object_key)
        await minio_client.delete_bucket(bucket_name)


@pytest.mark.asyncio
async def test_wrong_credentials() -> None:
    # Use random credentials that should fail
    client = MinioClient(endpoint=os.environ["MINIO_ENDPOINT"], access_key="wronguser", secret_key="wrongpass", secure=False)  # noqa: S106
    # MinIO should reject any operation with invalid credentials, including listing buckets.
    with pytest.raises(S3Error):
        await client.list_buckets()


def test_multipart_upload_stub() -> None:
    pass


def test_presigned_url_stub() -> None:
    pass


def test_metadata_handling_stub() -> None:
    pass


def test_versioning_stub() -> None:
    pass


@pytest.mark.asyncio
async def test_put_bytes_sends_and_keeps_a_sha256(minio_client: MinioClient) -> None:
    import hashlib

    bucket_name = f"test-bucket{gen_temp_suffix()}"
    try:
        await minio_client.put_bytes(bucket_name, "obj", OBJECT_CONTENT)
        assert await minio_client.stored_sha256(bucket_name, "obj") == hashlib.sha256(OBJECT_CONTENT).hexdigest()
        await minio_client.upload_file(bucket_name, "plain", __file__)  # written without a checksum
        assert await minio_client.stored_sha256(bucket_name, "plain") is None
    finally:
        for key in ("obj", "plain"):
            await minio_client.delete_object(bucket_name, key)
        await minio_client.delete_bucket(bucket_name)


def test_a_corrupted_upload_is_refused(minio_client: MinioClient) -> None:
    """What the server checks: a body that does not match the declared SHA-256 is rejected."""
    import base64
    import hashlib
    import io

    bucket_name = f"test-bucket{gen_temp_suffix()}"
    minio_client.create_bucket_sync(bucket_name)
    wrong = base64.b64encode(hashlib.sha256(b"something else").digest()).decode()
    try:
        with pytest.raises(S3Error):
            minio_client.client.put_object(
                bucket_name, "x", io.BytesIO(OBJECT_CONTENT), len(OBJECT_CONTENT), metadata={"x-amz-checksum-sha256": wrong}
            )
    finally:
        minio_client.client.remove_bucket(bucket_name)
