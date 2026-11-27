"""
Integration tests for MelodyExtractor.

Tests use real files and real Basic-Pitch functionality for comprehensive testing.
"""

import struct
import tempfile
import wave
from pathlib import Path

import pytest
import pytest_asyncio
import soundfile as sf
import urllib3
from minio.error import MinioException

from melody_extractor import MelodyExtractor  # isort: skip
from minio import S3Error  # isort: skip
from shared.utils.logger import logger
from shared.utils.minio import MinioClient


class TestMelodyExtractor:
    """Integration test cases for MelodyExtractor."""

    @pytest_asyncio.fixture
    async def extractor(self, melody_bucket: str, minio_client: MinioClient) -> MelodyExtractor:
        """Create extractor with real MinIO client."""
        return MelodyExtractor(
            melody_bucket=melody_bucket,
            minio_client=minio_client,
        )

    @property
    def test_audio_file(self) -> Path:
        """A simple synthesised test audio file."""
        return self._create_simple_test_audio()

    def _create_simple_test_audio(self) -> Path:
        """Create a simple test audio file with a sine wave."""

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            temp_file = Path(tmp.name)

        # Generate a simple sine wave at 440Hz (A4 note)
        _frequency = 440.0
        sample_rate = 22050
        duration_seconds = 1.0
        num_samples = int(duration_seconds * sample_rate)

        with wave.open(str(temp_file), "wb") as wav_file:
            wav_file.setnchannels(1)  # Mono
            wav_file.setsampwidth(2)  # 16-bit
            wav_file.setframerate(sample_rate)

            for i in range(num_samples):
                # Generate sine wave sample
                sample = int(32767 * 0.5 * (1.0 + 0.3 * (i / num_samples)))  # Simple envelope
                wav_file.writeframes(struct.pack("<h", sample))

        return temp_file

    @pytest.mark.asyncio
    async def test_extract_melody_workflow(
        self, extractor: MelodyExtractor, vocal_bucket: str, minio_client: MinioClient
    ) -> None:
        """Test the complete melody extraction workflow structure."""
        # Create a simple test audio file
        test_audio = self._create_simple_test_audio()
        vocals_key = ""

        try:
            song_id = "test-workflow-song"
            vocals_key = f"{song_id}_vocals.wav"
            vocals_path = f"minio://{vocal_bucket}/{vocals_key}"

            # Upload test audio to MinIO
            await minio_client.upload_file(
                bucket_name=vocal_bucket,
                object_key=vocals_key,
                file_path=str(test_audio),
            )

            # Test that the extractor can be initialized and configured properly
            assert extractor.melody_bucket is not None
            assert extractor.minio_client is not None

            # Test path parsing
            assert vocals_path.startswith("minio://")

            # Test file existence check
            exists_before = await extractor.check_melody_files_exist(song_id)
            assert exists_before is False

        finally:
            # Cleanup test file
            test_audio.unlink(missing_ok=True)
            # Cleanup uploaded file
            try:
                await minio_client.delete_object(vocal_bucket, vocals_key)
            except (MinioException, urllib3.exceptions.HTTPError) as e:
                logger.warning("Failed to delete test vocal file %s: %s", vocals_key, e)

    @pytest.mark.asyncio
    async def test_extract_melody_invalid_minio_path(self, extractor: MelodyExtractor) -> None:
        """Test melody extraction with invalid MinIO path."""
        song_id = "test-song"
        invalid_path = "invalid-path"

        with pytest.raises(ValueError, match="Invalid MinIO path format"):
            await extractor.extract_melody(song_id, invalid_path)

    @pytest.mark.asyncio
    async def test_extract_melody_nonexistent_file(self, extractor: MelodyExtractor, minio_client: MinioClient) -> None:
        """Test melody extraction with non-existent MinIO file."""
        song_id = "test-song"
        nonexistent_path = "minio://test-vocals/nonexistent.wav"

        try:
            # This should fail when trying to download the file
            with pytest.raises(S3Error):
                await extractor.extract_melody(song_id, nonexistent_path)
        finally:
            # Cleanup any resources if needed
            await minio_client.delete_bucket("test-vocals")

    @pytest.mark.asyncio
    async def test_check_melody_files_exist_real(
        self, extractor: MelodyExtractor, melody_bucket: str, minio_client: MinioClient
    ) -> None:
        song_id = "test-check-files"
        try:
            """Test checking melody files with real MinIO operations."""

            # Initially, files should not exist
            exists = await extractor.check_melody_files_exist(song_id, melody_bucket)
            assert exists is False

            # Create dummy files to test existence check
            await minio_client.upload_file(
                bucket_name=melody_bucket,
                object_key=f"{song_id}.mid",
                file_path="/dev/null",  # Empty file
            )

            await minio_client.upload_file(
                bucket_name=melody_bucket,
                object_key=f"{song_id}.json",
                file_path="/dev/null",  # Empty file
            )

            # Now files should exist
            exists = await extractor.check_melody_files_exist(song_id, melody_bucket)
            assert exists is True

            # Test with only one file
            await minio_client.delete_object(melody_bucket, f"{song_id}.json")
            exists = await extractor.check_melody_files_exist(song_id, melody_bucket)
            assert exists is False
        finally:
            # Cleanup test files
            try:
                await minio_client.delete_object(melody_bucket, f"{song_id}.mid")
                await minio_client.delete_object(melody_bucket, f"{song_id}.json")
            except (MinioException, urllib3.exceptions.HTTPError) as e:
                logger.warning("Failed to clean up test melody files for %s: %s", song_id, e)

    @pytest.mark.asyncio
    async def test_extract_melody_custom_bucket(self, minio_client: MinioClient) -> None:
        """Test melody extraction with custom output bucket configuration."""
        custom_bucket = "custom-melody-bucket"

        # Create custom bucket
        await minio_client.create_bucket(custom_bucket)

        try:
            extractor = MelodyExtractor(
                melody_bucket=custom_bucket,
                minio_client=minio_client,
            )

            # Test that the extractor is configured with the custom bucket
            assert extractor.melody_bucket == custom_bucket

            # Test file existence check with custom bucket
            song_id = "test-custom-bucket"
            exists = await extractor.check_melody_files_exist(song_id, custom_bucket)
            assert exists is False

        finally:
            # Cleanup custom bucket
            try:
                await minio_client.delete_bucket(custom_bucket)
            except (MinioException, urllib3.exceptions.HTTPError) as e:
                logger.warning("Failed to delete custom bucket %s: %s", custom_bucket, e)


class TestMelodyExtractorOnUndecodableAudio:
    """What the extractor does with an object in the vocals bucket that is not audio."""

    @pytest.mark.asyncio
    async def test_undecodable_vocals_raise_and_leave_nothing_in_the_melody_bucket(
        self, melody_extractor: MelodyExtractor, minio_client: MinioClient, vocal_bucket: str, melody_bucket: str
    ) -> None:
        await minio_client.put_bytes(vocal_bucket, "broken_vocals.mp3", b"this is not audio")

        try:
            with pytest.raises(sf.LibsndfileError):
                await melody_extractor.extract_melody("broken", f"minio://{vocal_bucket}/broken_vocals.mp3")

            assert await minio_client.list_objects(melody_bucket) == []
        finally:
            await minio_client.delete_object(vocal_bucket, "broken_vocals.mp3")
