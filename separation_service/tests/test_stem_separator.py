import os
import tempfile
import uuid
from contextlib import suppress
from pathlib import Path
from unittest.mock import patch

import pytest

from separation_engine import SeparationEngine
from shared.utils.minio import MinioClient
from stem_separator import StemSeparationError, StemSeparator


class TestStemSeparator:
    """Test cases for StemSeparator."""

    def test_init(self, vocal_bucket: str, accompaniment_bucket: str) -> None:
        """Test separator initialization with temp buckets."""
        separator = StemSeparator(
            vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket, model_name="spleeter:4stems"
        )

        assert separator.vocal_bucket == vocal_bucket
        assert separator.accompaniment_bucket == accompaniment_bucket
        assert separator.model_name == "spleeter:4stems"
        assert separator.separator is None
        assert separator.buckets_ready is True  # Buckets are created during initialization

    def test_init_default_values(self) -> None:
        """Test separator initialization with default values (patch MinioClient.create_bucket_sync directly)."""
        with patch("shared.utils.minio.MinioClient.create_bucket_sync") as mock_create_bucket_sync:
            separator = StemSeparator()

            assert separator.vocal_bucket == "karaoke-vocals"
            assert separator.accompaniment_bucket == "karaoke-accompaniment"
            assert separator.model_name == "spleeter:2stems"
            mock_create_bucket_sync.assert_any_call("karaoke-vocals")
            mock_create_bucket_sync.assert_any_call("karaoke-accompaniment")

    def test_separator_initialization_lazy(self, stem_separator: StemSeparator) -> None:
        """Test that separator is initialized lazily."""
        separator = stem_separator
        # Initially None
        assert separator.separator is None

    @pytest.mark.asyncio
    async def test_separate_audio_success(self, stem_separator: StemSeparator, tmp_path: Path) -> None:
        """Test successful audio separation."""
        separator = stem_separator

        with (
            patch.object(separator, "get_local_audio_path", return_value=str(tmp_path / "test_audio.mp3")),
            patch.object(
                separator,
                "perform_separation",
                return_value=(str(tmp_path / "vocals.wav"), str(tmp_path / "accompaniment.wav")),
            ),
            patch.object(separator, "upload_separated_part") as mock_upload,
            patch.object(separator, "cleanup_temp_files") as mock_cleanup,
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
            mock_cleanup.assert_called_once_with(
                [str(tmp_path / "test_audio.mp3"), str(tmp_path / "vocals.wav"), str(tmp_path / "accompaniment.wav")]
            )

    @pytest.mark.asyncio
    async def test_separate_audio_with_local_file(self, stem_separator: StemSeparator, tmp_path: Path) -> None:
        """Test audio separation with local file path."""
        separator = stem_separator

        # Create a temporary test file
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as temp_file:
            temp_file.write(b"fake audio data")
            temp_path = temp_file.name

        try:
            with (
                patch.object(
                    separator,
                    "perform_separation",
                    return_value=(str(tmp_path / "vocals.wav"), str(tmp_path / "accompaniment.wav")),
                ),
                patch.object(separator, "upload_separated_part") as mock_upload,
                patch.object(separator, "cleanup_temp_files") as _,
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
        separator = StemSeparator()

        with (
            patch.object(separator, "get_local_audio_path", side_effect=Exception("Download failed")),
            pytest.raises(StemSeparationError, match="Failed to separate audio for song test-song"),
        ):
            await separator.separate_audio("test-song", "minio://audio/test-song.mp3")

    @pytest.mark.asyncio
    async def test_get_local_audio_path_minio(self, stem_separator: StemSeparator) -> None:
        """Test getting local audio path from MinIO."""
        separator = stem_separator

        with patch.object(separator.minio_client, "download_file") as mock_download:
            result = await separator.get_local_audio_path("minio://audio/test-song.mp3")

            # Should return a temporary file path
            assert result.startswith(tempfile.gettempdir())
            assert result.endswith(".mp3")
            mock_download.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_local_audio_path_local_file(self, stem_separator: StemSeparator) -> None:
        """Test getting local audio path for local file."""
        separator = stem_separator

        # Create a temporary test file
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as temp_file:
            temp_file.write(b"fake audio data")
            temp_path = temp_file.name

        try:
            result = await separator.get_local_audio_path(temp_path)

            assert result == temp_path

        finally:
            os.unlink(temp_path)

    @pytest.mark.asyncio
    async def test_get_local_audio_path_file_not_found(self, stem_separator: StemSeparator) -> None:
        """Test getting local audio path for non-existent file."""
        separator = stem_separator

        with pytest.raises(FileNotFoundError):
            await separator.get_local_audio_path("/nonexistent/file.mp3")

    @pytest.mark.asyncio
    async def test_get_local_audio_path_invalid_minio_path(self, stem_separator: StemSeparator) -> None:
        """Test getting local audio path with invalid MinIO path."""
        separator = stem_separator

        with pytest.raises(ValueError, match="Invalid MinIO path format"):
            await separator.get_local_audio_path("minio://invalid-minio-path")

    @pytest.mark.asyncio
    async def test_perform_separation_success(self, stem_separator: StemSeparator, open_strings_wav: Path) -> None:
        """Test successful audio separation performance."""
        separator = stem_separator

        test_file = str(open_strings_wav)

        # Create actual temporary directory and files for separator output
        with tempfile.TemporaryDirectory() as temp_dir:
            result = await separator.perform_separation("test-song", test_file, temp_dir)

            # Verify the method returned valid file paths
            assert len(result) == 2
            assert result[0].endswith("vocals.mp3")
            assert result[1].endswith("accompaniment.mp3")

            # Verify files actually exist
            assert os.path.exists(result[0])
            assert os.path.exists(result[1])

    @pytest.mark.asyncio
    async def test_perform_separation_missing_vocal_file(self, stem_separator: StemSeparator) -> None:
        """Test separation when vocal file is missing."""
        separator = stem_separator

        test_file = "non-file"
        with tempfile.TemporaryDirectory() as temp_dir, pytest.raises(FileNotFoundError, match="not found"):
            await separator.perform_separation("test-song", test_file, temp_dir)

    @pytest.mark.asyncio
    async def test_upload_separated_part_success(self, stem_separator: StemSeparator) -> None:
        """Test successful upload of separated part."""
        separator = stem_separator

        # Create a temporary test file
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as temp_file:
            temp_file.write(b"fake audio data")
            temp_path = temp_file.name

        try:
            with patch.object(separator.minio_client, "upload_file", return_value=None) as mock_upload:
                result = await separator.upload_separated_part("test-song", temp_path, separator.vocal_bucket, "vocals")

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
    async def test_upload_separated_part_keys_the_object_by_option(self, stem_separator: StemSeparator) -> None:
        with (
            tempfile.NamedTemporaryFile(suffix=".mp3") as temp_file,
            patch.object(stem_separator.minio_client, "upload_file", return_value=None) as mock_upload,
        ):
            result = await stem_separator.upload_separated_part(
                "test-song", temp_file.name, stem_separator.vocal_bucket, "vocals", option="melband"
            )
        assert result == f"minio://{stem_separator.vocal_bucket}/test-song_melband_vocals.mp3"
        assert mock_upload.call_args.kwargs["object_key"] == "test-song_melband_vocals.mp3"

    @pytest.mark.asyncio
    async def test_separate_audio_keeps_each_qualitys_stems_apart(self, stem_separator: StemSeparator, tmp_path: Path) -> None:
        separator = stem_separator
        with (
            patch.object(separator, "get_local_audio_path", return_value=str(tmp_path / "in.mp3")),
            patch.object(separator, "perform_separation", return_value=("v.wav", "a.wav")),
            patch.object(separator, "upload_separated_part", return_value="minio://x/y") as mock_upload,
            patch.object(separator, "cleanup_temp_files"),
        ):
            await separator.separate_audio("test-song", "minio://audio/test-song.mp3", "bsr368")
        assert [call.kwargs.get("option") for call in mock_upload.call_args_list] == ["bsr368", "bsr368"]

    @pytest.mark.asyncio
    async def test_upload_separated_part_upload_error(self, stem_separator: StemSeparator) -> None:
        """Test upload of separated part with upload error."""
        separator = stem_separator

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_file:
            temp_file.write(b"fake audio data")
            temp_path = temp_file.name

        try:
            with (
                patch.object(separator.minio_client, "upload_file", side_effect=Exception("Upload failed")),
                pytest.raises(Exception, match="Upload failed"),
            ):
                await separator.upload_separated_part("test-song", temp_path, separator.vocal_bucket, "vocals")

        finally:
            os.unlink(temp_path)

    @pytest.mark.asyncio
    async def test_cleanup_temp_files(self, stem_separator: StemSeparator) -> None:
        """Test cleanup of temporary files."""
        separator = stem_separator

        # Create temporary test files
        temp_files: list[str] = []
        for _ in range(3):
            with tempfile.NamedTemporaryFile(delete=False) as temp_file_wrap:
                temp_files.append(temp_file_wrap.name)

        try:
            # All files should exist
            for temp_file in temp_files:
                assert os.path.exists(temp_file)

            await separator.cleanup_temp_files(temp_files)

            # All files should be deleted
            for temp_file in temp_files:
                assert not os.path.exists(temp_file)

        finally:
            # Clean up any remaining files
            for temp_file in temp_files:
                with suppress(OSError):
                    os.unlink(temp_file)

    @pytest.mark.asyncio
    async def test_cleanup_temp_files_with_missing_files(self, stem_separator: StemSeparator, tmp_path: Path) -> None:
        """Test cleanup when some files don't exist."""
        separator = stem_separator

        temp_files = [str(tmp_path / "nonexistent1.wav"), str(tmp_path / "nonexistent2.wav")]

        # Should not raise exception for missing files
        await separator.cleanup_temp_files(temp_files)

    @pytest.mark.asyncio
    async def test_bucket_creation_on_init(self, minio_client: MinioClient) -> None:
        """Test that buckets are created during initialization with real MinIO client."""
        # Create unique bucket names for this test
        vocal_bucket = f"test-vocals-{uuid.uuid4().hex[:8]}"
        accompaniment_bucket = f"test-accompaniment-{uuid.uuid4().hex[:8]}"

        try:
            # Create separator with custom bucket names
            separator = StemSeparator(vocal_bucket=vocal_bucket, accompaniment_bucket=accompaniment_bucket)

            # Verify buckets were created
            buckets = await minio_client.list_buckets()
            assert vocal_bucket in buckets, f"Bucket {vocal_bucket} should exist after separator creation"
            assert accompaniment_bucket in buckets, f"Bucket {accompaniment_bucket} should exist after separator creation"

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

    def test_custom_model_name(self, stem_separator: StemSeparator) -> None:
        """Test separator with custom model name."""
        separator = stem_separator

        assert separator.model_name == "spleeter:2stems"

    def test_custom_bucket_names(self, stem_separator: StemSeparator) -> None:
        """Test separator with custom bucket names."""
        separator = stem_separator

        # The fixture creates unique bucket names, so we just verify they are set
        assert separator.vocal_bucket is not None
        assert separator.accompaniment_bucket is not None
        assert separator.vocal_bucket != separator.accompaniment_bucket


class _SixStemEngine(SeparationEngine):
    """Stands in for SeparationEngine: writes the files a stems6 run leaves in the output directory."""

    def separate(self, audio_path: str, output_dir: str, quality: str = "high") -> tuple[str, str]:  # noqa: ARG002 - the signature of the real one
        for name in ("vocals", "accompaniment", "drums", "bass", "guitar", "piano", "other"):
            (Path(output_dir) / f"{name}.mp3").write_bytes(name.encode())
        return str(Path(output_dir) / "vocals.mp3"), str(Path(output_dir) / "accompaniment.mp3")


async def _separate_with_six_stems(separator: StemSeparator, tmp_path: Path) -> dict[str, str]:
    audio = tmp_path / "in.mp3"
    audio.write_bytes(b"x")
    separator.separator = _SixStemEngine()
    return await separator.separate_audio("song-1", str(audio), "stems6")


@pytest.mark.asyncio
async def test_the_kept_stems_are_stored_beside_the_accompaniment(stem_separator: StemSeparator, tmp_path: Path) -> None:
    result = await _separate_with_six_stems(stem_separator, tmp_path)

    bucket = stem_separator.accompaniment_bucket
    for name in ("drums", "bass", "guitar", "piano", "other"):
        key = f"song-1_stems6_{name}.mp3"
        assert result[name] == f"minio://{bucket}/{key}"
        assert await stem_separator.minio_client.object_exists(bucket, key)


@pytest.mark.asyncio
async def test_stems6_still_stores_the_vocals_and_accompaniment_pair(stem_separator: StemSeparator, tmp_path: Path) -> None:
    result = await _separate_with_six_stems(stem_separator, tmp_path)

    assert await stem_separator.minio_client.object_exists(stem_separator.vocal_bucket, "song-1_stems6_vocals.mp3")
    assert await stem_separator.minio_client.object_exists(
        stem_separator.accompaniment_bucket, "song-1_stems6_accompaniment.mp3"
    )
    assert result["vocals"].endswith("song-1_stems6_vocals.mp3")


@pytest.mark.asyncio
async def test_an_option_that_keeps_no_stems_stores_only_the_pair(stem_separator: StemSeparator, tmp_path: Path) -> None:
    audio = tmp_path / "in.mp3"
    audio.write_bytes(b"x")
    stem_separator.separator = _SixStemEngine()
    result = await stem_separator.separate_audio("song-2", str(audio), "high")

    assert sorted(result) == ["accompaniment", "vocals"]
    assert not await stem_separator.minio_client.object_exists(stem_separator.accompaniment_bucket, "song-2_high_drums.mp3")
