import asyncio
import base64
import hashlib
import io
import os

from dotenv import load_dotenv  # isort: skip
from minio import Minio  # isort: skip
from minio.error import S3Error  # isort: skip

from shared.utils.logger import logger  # isort: skip

load_dotenv()


class MinioClient:
    def __init__(
        self,
        endpoint: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        *,
        secure: bool | None = None,
    ) -> None:
        self.endpoint = endpoint or os.getenv("MINIO_ENDPOINT")
        self.access_key = access_key or os.getenv("MINIO_ACCESS_KEY")
        self.secret_key = secret_key or os.getenv("MINIO_SECRET_KEY")

        if not self.endpoint:
            logger.error("MINIO_ENDPOINT is not set")
            exit(1)
        if not self.access_key:
            logger.error("MINIO_ACCESS_KEY is not set")
            exit(1)
        if not self.secret_key:
            logger.error("MINIO_SECRET_KEY is not set")
            exit(1)
        # MINIO_SECURE=true for TLS; any other value (or none) is plain HTTP
        self.secure = secure if secure is not None else os.getenv("MINIO_SECURE", "false").strip().lower() == "true"
        self.client = Minio(self.endpoint, access_key=self.access_key, secret_key=self.secret_key, secure=self.secure)

    async def create_bucket(self, bucket_name: str) -> None:
        await asyncio.to_thread(self._create_bucket_sync, bucket_name)

    def create_bucket_sync(self, bucket_name: str) -> None:
        """Synchronous version of create_bucket."""
        self._create_bucket_sync(bucket_name)

    def _create_bucket_sync(self, bucket_name: str) -> None:
        if not self.client.bucket_exists(bucket_name):
            self.client.make_bucket(bucket_name)

    async def list_buckets(self) -> list[str]:
        return await asyncio.to_thread(lambda: [bucket.name for bucket in self.client.list_buckets()])

    async def delete_bucket(self, bucket_name: str) -> None:
        await asyncio.to_thread(self.client.remove_bucket, bucket_name)

    async def upload_file(
        self,
        bucket_name: str,
        object_key: str,
        file_path: str,
        metadata: dict[str, str | list[str] | tuple[str]] | None = None,
    ) -> None:
        await self.create_bucket(bucket_name)
        await asyncio.to_thread(self.client.fput_object, bucket_name, object_key, file_path, metadata=metadata)

    async def put_bytes(
        self,
        bucket_name: str,
        object_key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> None:
        """
        Store in-memory ``data`` as an object (creates the bucket if needed).

        The SHA-256 goes with it: the server refuses the object if what arrived differs, and keeps the checksum
        so it can be read back later (``stored_sha256``).
        """
        await self.create_bucket(bucket_name)
        checksum = base64.b64encode(hashlib.sha256(data).digest()).decode()
        await asyncio.to_thread(
            self.client.put_object,
            bucket_name,
            object_key,
            io.BytesIO(data),
            len(data),
            content_type=content_type,
            metadata={"x-amz-checksum-sha256": checksum},
        )

    async def stored_sha256(self, bucket_name: str, object_key: str) -> str | None:
        """The SHA-256 (hex) the server recorded for an object when it was written, or None if it has none."""
        stat = await asyncio.to_thread(
            self.client.stat_object, bucket_name, object_key, extra_headers={"x-amz-checksum-mode": "ENABLED"}
        )
        value = next((v for k, v in (stat.metadata or {}).items() if k.lower() == "x-amz-checksum-sha256"), None)
        return base64.b64decode(value).hex() if value else None

    async def download_file(self, bucket_name: str, object_key: str, file_path: str) -> None:
        logger.debug("Downloading %s/%s to %s", bucket_name, object_key, file_path)
        await self.create_bucket(bucket_name)
        await asyncio.to_thread(self.client.fget_object, bucket_name, object_key, file_path)
        logger.debug("Downloaded %s/%s to %s", bucket_name, object_key, file_path)

    async def list_objects(self, bucket_name: str) -> list[str | None]:
        """The object names in a bucket; S3Error with code NoSuchBucket when there is no such bucket."""
        return await asyncio.to_thread(lambda: [obj.object_name for obj in self.client.list_objects(bucket_name)])

    async def delete_object(self, bucket_name: str, object_key: str) -> None:
        await self.create_bucket(bucket_name)
        await asyncio.to_thread(self.client.remove_object, bucket_name, object_key)

    async def object_exists(self, bucket_name: str, object_key: str) -> bool:
        """Check if an object exists in MinIO."""
        try:
            await self.get_object_metadata(bucket_name, object_key)
        except S3Error as e:
            if e.code in ("NoSuchKey", "NoSuchBucket"):
                return False
            raise  # anything else (no connection, no permission) is not "absent"
        return True

    async def get_object_metadata(self, bucket_name: str, object_key: str) -> dict[str, str | int]:
        """Get metadata for an object in MinIO."""
        await self.create_bucket(bucket_name)
        stat = await asyncio.to_thread(self.client.stat_object, bucket_name, object_key)
        metadata: dict[str, str | int] = {}
        if stat.metadata:
            # MinIO metadata is stored with 'x-amz-meta-' prefix
            for key, value in stat.metadata.items():
                if key.startswith("x-amz-meta-"):
                    metadata[key.replace("x-amz-meta-", "", 1)] = str(value)
        return metadata

    async def get_object(self, bucket_name: str, object_key: str) -> bytes:
        """Get object content from MinIO."""
        await self.create_bucket(bucket_name)
        response = await asyncio.to_thread(self.client.get_object, bucket_name, object_key)
        try:
            data: bytes = await asyncio.to_thread(response.read)
        finally:  # hand the connection back even when reading fails
            response.close()
            response.release_conn()
        return data
