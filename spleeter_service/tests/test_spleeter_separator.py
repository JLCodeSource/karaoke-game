import os
import tempfile
import uuid
from contextlib import suppress
from pathlib import Path
from unittest.mock import patch

import pytest

from shared.utils.minio import MinioClient
from spleeter_separator import SpleeterSeparationError, SpleeterSeparator


class TestSpleeterSeparator:
    """Test cases for SpleeterSeparator."""

    def test_init(self, vocal_bucket: str, accompaniment_bucket: str) -> None:
        """Test separator initialization with temp buckets."""
        separator = SpleeterSeparator(
            vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket, model_name="spleeter:4stems"
        )

        assert separator.vocal_bucket == vocal_bucket
        assert separator.accompaniment_bucket == accompaniment_bucket
        assert separator.model_name == "spleeter:4stems"
        assert separator.separator is None
        assert separator._bucket_created is True  # Buckets are created during initialization  # noqa: SLF001

    def test_init_default_values(self) -> None:
        """Test separator initialization with default values (patch MinioClient.create_bucket_sync directly)."""
        with patch("shared.utils.minio.MinioClient.create_bucket_sync") as mock_create_bucket_sync:
            separator = SpleeterSeparator()

            assert separator.vocal_bucket == "karaoke-vocals"
            assert separator.accompaniment_bucket == "karaoke-accompaniment"
            assert separator.model_name == "spleeter:2stems"
            mock_create_bucket_sync.assert_any_call("karaoke-vocals")
            mock_create_bucket_sync.assert_any_call("karaoke-accompaniment")

    def test_separator_initialization_lazy(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test that separator is initialized lazily."""
        separator = spleeter_separator
        # Initially None
        assert separator.separator is None

    @pytest.mark.asyncio
    async def test_separate_audio_success(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test successful audio separation."""
        separator = spleeter_separator

        with (
            patch.object(separator, "_get_local_audio_path", return_value="/tmp/test_audio.mp3"),  # noqa: S108
            patch.object(separator, "_perform_separation", return_value=("/tmp/vocals.wav", "/tmp/accompaniment.wav")),  # noqa: S108
            patch.object(separator, "_upload_separated_part") as mock_upload,
            patch.object(separator, "_cleanup_temp_files") as mock_cleanup,
        ):
            mock_upload.side_effect = [
                f"minio://{separator.vocal_bucket}/test-song_vocals.wav",
                f"minio://{separator.accompaniment_bucket}/test-song_accompaniment.wav",
            ]

            result = await separator.separate_audio("test-song", "minio://audio/test-song.mp3")

            expected = {
                "vocals": f"minio://{separator.vocal_bucket}/test-song_vocals.wav",
                "accompaniment": f"minio://{separator.accompaniment_bucket}/test-song_accompaniment.wav",
            }
            assert result == expected

            # Verify all methods were called
            mock_cleanup.assert_called_once_with(["/tmp/test_audio.mp3", "/tmp/vocals.wav", "/tmp/accompaniment.wav"])  # noqa: S108

    @pytest.mark.asyncio
    async def test_separate_audio_with_local_file(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test audio separation with local file path."""
        separator = spleeter_separator

        # Create a temporary test file
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as temp_file:
            temp_file.write(b"fake audio data")
            temp_path = temp_file.name

        try:
            with (
                patch.object(separator, "_perform_separation", return_value=("/tmp/vocals.wav", "/tmp/accompaniment.wav")),  # noqa: S108
                patch.object(separator, "_upload_separated_part") as mock_upload,
                patch.object(separator, "_cleanup_temp_files") as _,
            ):
                mock_upload.side_effect = [
                    f"minio://{separator.vocal_bucket}/test-song_vocals.wav",
                    f"minio://{separator.accompaniment_bucket}/test-song_accompaniment.wav",
                ]

                result = await separator.separate_audio("test-song", temp_path)

                expected = {
                    "vocals": f"minio://{separator.vocal_bucket}/test-song_vocals.wav",
                    "accompaniment": f"minio://{separator.accompaniment_bucket}/test-song_accompaniment.wav",
                }
                assert result == expected

        finally:
            os.unlink(temp_path)

    @pytest.mark.asyncio
    async def test_separate_audio_separation_error(self) -> None:
        """Test audio separation with separation error."""
        separator = SpleeterSeparator()

        with (
            patch.object(separator, "_get_local_audio_path", side_effect=Exception("Download failed")),
            pytest.raises(SpleeterSeparationError, match="Failed to separate audio for song test-song"),
        ):
            await separator.separate_audio("test-song", "minio://audio/test-song.mp3")

    @pytest.mark.asyncio
    async def test_get_local_audio_path_minio(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test getting local audio path from MinIO."""
        separator = spleeter_separator

        with patch.object(separator.minio_client, "download_file") as mock_download:
            result = await separator._get_local_audio_path("minio://audio/test-song.mp3")  # noqa: SLF001

            # Should return a temporary file path
            assert result.startswith("/tmp/")  # noqa: S108
            assert result.endswith(".mp3")
            mock_download.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_local_audio_path_local_file(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test getting local audio path for local file."""
        separator = spleeter_separator

        # Create a temporary test file
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as temp_file:
            temp_file.write(b"fake audio data")
            temp_path = temp_file.name

        try:
            result = await separator._get_local_audio_path(temp_path)  # noqa: SLF001

            assert result == temp_path

        finally:
            os.unlink(temp_path)

    @pytest.mark.asyncio
    async def test_get_local_audio_path_file_not_found(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test getting local audio path for non-existent file."""
        separator = spleeter_separator

        with pytest.raises(FileNotFoundError):
            await separator._get_local_audio_path("/nonexistent/file.mp3")  # noqa: SLF001

    @pytest.mark.asyncio
    async def test_get_local_audio_path_invalid_minio_path(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test getting local audio path with invalid MinIO path."""
        separator = spleeter_separator

        with pytest.raises(ValueError, match="Invalid MinIO path format"):
            await separator._get_local_audio_path("minio://invalid-minio-path")  # noqa: SLF001

    @pytest.mark.asyncio
    async def test_perform_separation_success(self, spleeter_separator: SpleeterSeparator, open_strings_wav: Path) -> None:
        """Test successful audio separation performance."""
        separator = spleeter_separator

        test_file = str(open_strings_wav)

        # Create actual temporary directory and files for Spleeter output
        with tempfile.TemporaryDirectory() as temp_dir:
            result = await separator._perform_separation("test-song", test_file, temp_dir)  # noqa: SLF001

            # Verify the method returned valid file paths
            assert len(result) == 2
            assert result[0].endswith("vocals.mp3")
            assert result[1].endswith("accompaniment.mp3")

            # Verify files actually exist
            assert os.path.exists(result[0])
            assert os.path.exists(result[1])

    @pytest.mark.asyncio
    async def test_perform_separation_missing_vocal_file(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test separation when vocal file is missing."""
        separator = spleeter_separator

        test_file = "non-file"
        with tempfile.TemporaryDirectory() as temp_dir, pytest.raises(FileNotFoundError, match="not found"):
            await separator._perform_separation("test-song", test_file, temp_dir)  # noqa: SLF001

    @pytest.mark.asyncio
    async def test_upload_separated_part_success(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test successful upload of separated part."""
        separator = spleeter_separator

        # Create a temporary test file
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as temp_file:
            temp_file.write(b"fake audio data")
            temp_path = temp_file.name

        try:
            with patch.object(separator.minio_client, "upload_file", return_value=None) as mock_upload:
                result = await separator._upload_separated_part("test-song", temp_path, separator.vocal_bucket, "vocals")  # noqa: SLF001

                expected_path = f"minio://{separator.vocal_bucket}/test-song_vocals.mp3"
                assert result == expected_path

                mock_upload.assert_called_once_with(
                    bucket_name=separator.vocal_bucket,
                    object_key="test-song_vocals.mp3",
                    file_path=temp_path,
                    metadata={
                        "song_id": "test-song",
                        "part_type": "vocals",
                        "content_type": "audio/mp3",
                        "original_filename": os.path.basename(temp_path),
                    },
                )

        finally:
            os.unlink(temp_path)

    @pytest.mark.asyncio
    async def test_upload_separated_part_upload_error(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test upload of separated part with upload error."""
        separator = spleeter_separator

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_file:
            temp_file.write(b"fake audio data")
            temp_path = temp_file.name

        try:
            with (
                patch.object(separator.minio_client, "upload_file", side_effect=Exception("Upload failed")),
                pytest.raises(Exception, match="Upload failed"),
            ):
                await separator._upload_separated_part("test-song", temp_path, separator.vocal_bucket, "vocals")  # noqa: SLF001

        finally:
            os.unlink(temp_path)

    @pytest.mark.asyncio
    async def test_cleanup_temp_files(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test cleanup of temporary files."""
        separator = spleeter_separator

        # Create temporary test files
        temp_files: list[str] = []
        for _ in range(3):
            with tempfile.NamedTemporaryFile(delete=False) as temp_file_wrap:
                temp_files.append(temp_file_wrap.name)

        try:
            # All files should exist
            for temp_file in temp_files:
                assert os.path.exists(temp_file)

            await separator._cleanup_temp_files(temp_files)  # noqa: SLF001

            # All files should be deleted
            for temp_file in temp_files:
                assert not os.path.exists(temp_file)

        finally:
            # Clean up any remaining files
            for temp_file in temp_files:
                with suppress(OSError):
                    os.unlink(temp_file)

    @pytest.mark.asyncio
    async def test_cleanup_temp_files_with_missing_files(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test cleanup when some files don't exist."""
        separator = spleeter_separator

        temp_files = ["/tmp/nonexistent1.wav", "/tmp/nonexistent2.wav"]  # noqa: S108

        # Should not raise exception for missing files
        await separator._cleanup_temp_files(temp_files)  # noqa: SLF001

    @pytest.mark.asyncio
    async def test_bucket_creation_on_init(self, minio_client: MinioClient) -> None:
        """Test that buckets are created during initialization with real MinIO client."""
        # Create unique bucket names for this test
        vocal_bucket = f"test-vocals-{uuid.uuid4().hex[:8]}"
        accompaniment_bucket = f"test-accompaniment-{uuid.uuid4().hex[:8]}"

        try:
            # Create separator with custom bucket names
            separator = SpleeterSeparator(vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket)

            # Verify buckets were created
            try:
                objects = await minio_client.list_objects(vocal_bucket)
                assert objects is not None, f"Bucket {vocal_bucket} should exist after separator creation"
            except Exception as e:
                pytest.fail(f"Bucket {vocal_bucket} was not created: {e}")

            try:
                objects = await minio_client.list_objects(accompaniment_bucket)
                assert objects is not None, f"Bucket {accompaniment_bucket} should exist after separator creation"
            except Exception as e:
                pytest.fail(f"Bucket {accompaniment_bucket} was not created: {e}")

            # Verify separator has correct bucket names
            assert separator.vocal_bucket == vocal_bucket
            assert separator.accompaniment_bucket == accompaniment_bucket

        finally:
            # Clean up buckets
            for bucket in [vocal_bucket, accompaniment_bucket]:
                objects = await minio_client.list_objects(bucket)
                for obj in objects:
                    if obj:
                        await minio_client.delete_object(bucket, obj)
                await minio_client.delete_bucket(bucket)

    def test_custom_model_name(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test separator with custom model name."""
        separator = spleeter_separator

        assert separator.model_name == "spleeter:2stems"

    def test_custom_bucket_names(self, spleeter_separator: SpleeterSeparator) -> None:
        """Test separator with custom bucket names."""
        separator = spleeter_separator

        # The fixture creates unique bucket names, so we just verify they are set
        assert separator.vocal_bucket is not None
        assert separator.accompaniment_bucket is not None
        assert separator.vocal_bucket != separator.accompaniment_bucket
