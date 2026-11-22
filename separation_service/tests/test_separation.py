import asyncio
import wave
from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_separate_vocals_success(tmp_path: Path) -> None:
    from separation_service import separate_vocals

    # Create a short silent WAV file
    input_audio = tmp_path / "input.wav"
    vocals_output = tmp_path / "vocals.wav"
    accompaniment_output = tmp_path / "accompaniment.wav"
    with wave.open(str(input_audio), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00" * 44100)  # 1 second silence
    await separate_vocals(str(input_audio), str(vocals_output), str(accompaniment_output))
    assert vocals_output.exists()
    assert accompaniment_output.exists()
    assert vocals_output.stat().st_size > 0
    assert accompaniment_output.stat().st_size > 0


@pytest.mark.asyncio
async def test_separate_vocals_missing_file(tmp_path: Path) -> None:
    from separation_service import separate_vocals

    input_audio = tmp_path / "missing.wav"
    vocals_output = tmp_path / "vocals.wav"
    accompaniment_output = tmp_path / "accompaniment.wav"
    with pytest.raises(FileNotFoundError):
        await separate_vocals(str(input_audio), str(vocals_output), str(accompaniment_output))


@pytest.mark.asyncio
async def test_separate_vocals_invalid_audio(tmp_path: Path) -> None:
    from separation_engine import SeparationError as SeparationError
    from separation_service import separate_vocals

    input_audio = tmp_path / "invalid.wav"
    vocals_output = tmp_path / "vocals.wav"
    accompaniment_output = tmp_path / "accompaniment.wav"
    input_audio.write_text("not a wav file")
    with pytest.raises(SeparationError):
        await separate_vocals(str(input_audio), str(vocals_output), str(accompaniment_output))


@pytest.mark.asyncio
async def test_separate_vocals_overwrite(tmp_path: Path) -> None:
    from separation_service import separate_vocals

    input_audio = tmp_path / "input.wav"
    vocals_output = tmp_path / "vocals.wav"
    accompaniment_output = tmp_path / "accompaniment.wav"
    with wave.open(str(input_audio), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00" * 44100)
    # Create dummy output files to simulate overwrite
    vocals_output.write_bytes(b"dummy")
    accompaniment_output.write_bytes(b"dummy")
    with pytest.raises(FileExistsError):
        await separate_vocals(str(input_audio), str(vocals_output), str(accompaniment_output))


@pytest.mark.asyncio
async def test_separate_vocals_short_audio(tmp_path: Path) -> None:
    from separation_service import separate_vocals

    input_audio = tmp_path / "short.wav"
    vocals_output = tmp_path / "vocals.wav"
    accompaniment_output = tmp_path / "accompaniment.wav"
    with wave.open(str(input_audio), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00" * 100)  # very short
    await separate_vocals(str(input_audio), str(vocals_output), str(accompaniment_output))
    assert vocals_output.exists()
    assert accompaniment_output.exists()


@pytest.mark.asyncio
async def test_separate_vocals_custom_paths(tmp_path: Path) -> None:
    from separation_service import separate_vocals

    input_audio = tmp_path / "input.wav"
    custom_vocals = tmp_path / "custom_vocals.wav"
    custom_accomp = tmp_path / "custom_accomp.wav"
    with wave.open(str(input_audio), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00" * 44100)
    await separate_vocals(str(input_audio), str(custom_vocals), str(custom_accomp))
    assert custom_vocals.exists()
    assert custom_accomp.exists()


@pytest.mark.slow
@pytest.mark.asyncio
async def test_separate_vocals_valid_mp3(tmp_path: Path) -> None:
    from separation_service import separate_vocals

    # Create a short silent WAV file
    input_wav = tmp_path / "input.wav"
    vocals_output = tmp_path / "vocals.wav"
    accompaniment_output = tmp_path / "accompaniment.wav"
    with wave.open(str(input_wav), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00" * 44100)  # 1 second silence
    # Convert WAV to MP3 using ffmpeg
    input_mp3 = tmp_path / "input.mp3"
    ffmpeg = await asyncio.create_subprocess_exec(
        "/usr/bin/ffmpeg",
        "-y",
        "-i",
        str(input_wav),
        str(input_mp3),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    assert await ffmpeg.wait() == 0, "ffmpeg could not make the test MP3"
    # Run the separator on the MP3 file
    await separate_vocals(str(input_mp3), str(vocals_output), str(accompaniment_output))
    assert vocals_output.exists()
    assert accompaniment_output.exists()
    assert vocals_output.stat().st_size > 0
    assert accompaniment_output.stat().st_size > 0


@pytest.mark.asyncio
async def test_separate_vocals_unsupported_format(tmp_path: Path) -> None:
    from separation_engine import SeparationError as SeparationError
    from separation_service import separate_vocals

    input_audio = tmp_path / "input.mp3"
    vocals_output = tmp_path / "vocals.wav"
    accompaniment_output = tmp_path / "accompaniment.wav"
    input_audio.write_bytes(b"not an mp3")
    with pytest.raises(SeparationError):
        await separate_vocals(str(input_audio), str(vocals_output), str(accompaniment_output))


@pytest.mark.asyncio
async def test_separate_vocals_empty_file(tmp_path: Path) -> None:
    """Test handling of completely empty audio file."""
    from separation_service import separate_vocals

    input_audio = tmp_path / "empty.wav"
    vocals_output = tmp_path / "vocals.wav"
    accompaniment_output = tmp_path / "accompaniment.wav"

    # Create an empty WAV file
    with wave.open(str(input_audio), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"")  # Empty frames

    # An empty file has nothing to separate: it is rejected with a clear error and no outputs are written
    from separation_engine import SeparationError

    with pytest.raises(SeparationError, match="no audio frames"):
        await separate_vocals(str(input_audio), str(vocals_output), str(accompaniment_output))
    assert not vocals_output.exists()
    assert not accompaniment_output.exists()
