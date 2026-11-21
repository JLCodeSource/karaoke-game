import asyncio
import base64
import hashlib
import io
import os

from dotenv import load_dotenv  # isort: skip
from minio import Minio  # type: ignore # isort: skip
from minio.error import S3Error  # type: ignore # isort: skip

from shared.utils.logger import logger  # isort: skip

load_dotenv()


class MinioClient:
    def __init__(
        self,
        endpoint: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        secure: bool = False,  # noqa: FBT001, FBT002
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
        self.secure = secure or bool(os.getenv("MINIO_SECURE", False))  # noqa: FBT003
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
        metadata: dict[str, str | int] | None = None,
    ) -> None:
        await self.create_bucket(bucket_name)
        await asyncio.to_thread(self.client.fput_object, bucket_name, object_key, file_path, metadata=metadata)  # pyright: ignore[reportArgumentType]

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
        logger.debug(f"Downloading {bucket_name}/{object_key} to {file_path}")
        await self.create_bucket(bucket_name)
        await asyncio.to_thread(self.client.fget_object, bucket_name, object_key, file_path)
        logger.debug(f"Downloaded {bucket_name}/{object_key} to {file_path}")

    async def list_objects(self, bucket_name: str) -> list[str | None]:
        # Check if bucket exists, raise S3Error if not
        exists = await asyncio.to_thread(self.client.bucket_exists, bucket_name)
        if not exists:
            msg = "NoSuchBucket"
            raise S3Error(
                code=msg,
                message="The specified bucket does not exist",
                bucket_name=bucket_name,
                object_name=None,
                request_id=None,
                host_id=None,
                response=None,  # pyright: ignore[reportArgumentType]
                resource=None,
            )
        return await asyncio.to_thread(lambda: [obj.object_name for obj in self.client.list_objects(bucket_name)])

    async def delete_object(self, bucket_name: str, object_key: str) -> None:
        await self.create_bucket(bucket_name)
        await asyncio.to_thread(self.client.remove_object, bucket_name, object_key)

    async def object_exists(self, bucket_name: str, object_key: str) -> bool:
        """Check if an object exists in MinIO."""
        try:
            await self.get_object_metadata(bucket_name, object_key)
            return True
        except S3Error as e:
            if e.code == "NoSuchKey":
                return False
            raise
        except Exception:
            return False

    async def get_object_metadata(self, bucket_name: str, object_key: str) -> dict[str, str | int]:
        """Get metadata for an object in MinIO."""
        await self.create_bucket(bucket_name)
        try:
            # Use stat_object to get object metadata
            stat = await asyncio.to_thread(self.client.stat_object, bucket_name, object_key)
            # Extract metadata from the stat object
            metadata: dict[str, str | int] = {}
            if hasattr(stat, "metadata") and stat.metadata:
                # MinIO metadata is stored with 'x-amz-meta-' prefix
                for key, value in stat.metadata.items():
                    if key.startswith("x-amz-meta-"):
                        clean_key = key.replace("x-amz-meta-", "", 1)
                        metadata[clean_key] = str(value)
            return metadata
        except Exception as e:
            logger.warning(f"Failed to get metadata for {bucket_name}/{object_key}: {e}")
            raise

    async def get_object(self, bucket_name: str, object_key: str) -> bytes:
        """Get object content from MinIO."""
        await self.create_bucket(bucket_name)
        try:
            response = await asyncio.to_thread(self.client.get_object, bucket_name, object_key)
            data: bytes = await asyncio.to_thread(response.read)
            response.close()
            response.release_conn()
            return data
        except Exception as e:
            logger.error(f"Failed to get object {bucket_name}/{object_key}: {e}")
            raise
