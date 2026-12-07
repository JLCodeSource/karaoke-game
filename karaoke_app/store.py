"""MinIO-backed song store: where the API puts and finds everything that belongs to a song.

Objects (``{id}`` is the song's UUID):

======================  ====================================================
karaoke-source          ``{id}.{ext}`` the uploaded audio, ``{id}.manifest.json``, ``{id}.status.json``,
                        ``{id}.cover`` the cover art (PNG, JPEG or WebP)
karaoke-lyrics          ``{id}.json`` a list of ``{text, start, duration}``; ``{id}.aligned.json`` the same lines
                        aligned to the vocal stem, with word times (``shared/schemas/lyric_alignment.py``);
                        ``{id}.words.json`` word times as LRCLIB has them (kept when the song is reprocessed)
karaoke-vocals          ``{id}_{option}_vocals.mp3``, one per separation option that was run (the separator writes
                        them; ``supplied`` is the stem uploaded with the song). The manifest's ``active_option``
                        says which one plays. Stems from before options were kept are ``{id}_vocals.mp3``.
karaoke-accompaniment   ``{id}_{option}_accompaniment.mp3``, likewise
karaoke-melody          ``{id}.json`` notes and ``{id}.mid``
======================  ====================================================
"""

import json
import time
from typing import Any, Protocol

import urllib3
from minio.error import MinioException, S3Error

from settings import Settings
from shared.schemas.lyric_alignment import AlignedLyrics, WordTimedLyrics
from shared.schemas.song_package import LyricItem, SongManifest, StoredSong, normalize_lyrics
from shared.separation_options import SEPARATION_OPTIONS, SUPPLIED_OPTION, option_names, stem_key
from shared.utils.logger import logger


class ObjectStorage(Protocol):
    """The part of shared.utils.minio.MinioClient the store uses (tests substitute an in-memory fake)."""

    async def put_bytes(self, bucket_name: str, object_key: str, data: bytes, content_type: str = ...) -> None: ...
    async def get_object(self, bucket_name: str, object_key: str) -> bytes: ...
    async def object_exists(self, bucket_name: str, object_key: str) -> bool: ...
    async def delete_object(self, bucket_name: str, object_key: str) -> None: ...
    async def list_objects(self, bucket_name: str) -> list[str | None]: ...


async def list_names(storage: ObjectStorage, bucket: str) -> list[str | None]:
    """The object names in a bucket; none when the bucket does not exist yet (buckets appear with their first object)."""
    try:
        return await storage.list_objects(bucket)
    except S3Error as err:
        if err.code == "NoSuchBucket":
            return []
        raise


class NotAnImageError(ValueError):
    def __init__(self) -> None:
        super().__init__("cover art must be a PNG, JPEG or WebP image")


def image_type(data: bytes) -> str | None:
    """The media type of a PNG, JPEG or WebP image, read from its first bytes; None for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def lyrics_json(lyrics: list[LyricItem]) -> bytes:
    """Lyrics as the JSON document the lyrics bucket holds (and the player reads)."""
    return json.dumps([item.model_dump() for item in lyrics]).encode()


class SongStore:
    def __init__(self, storage: ObjectStorage, settings: Settings) -> None:
        self.storage = storage
        self.settings = settings

    # keys -----------------------------------------------------------------------------------------------------
    def manifest_key(self, song_id: str) -> str:
        return f"{song_id}.manifest.json"

    def status_key(self, song_id: str) -> str:
        return f"{song_id}.status.json"

    @staticmethod
    def vocals_key(song_id: str, option: str | None = None) -> str:
        return stem_key(song_id, option, "vocals")

    @staticmethod
    def aligned_key(song_id: str) -> str:
        return f"{song_id}.aligned.json"

    @staticmethod
    def words_key(song_id: str) -> str:
        return f"{song_id}.words.json"

    @staticmethod
    def plain_key(song_id: str) -> str:
        return f"{song_id}.plain.json"

    @staticmethod
    def accompaniment_key(song_id: str, option: str | None = None) -> str:
        return stem_key(song_id, option, "accompaniment")

    # writes ---------------------------------------------------------------------------------------------------
    async def put_song(
        self,
        song_id: str,
        manifest: SongManifest,
        audio: bytes,
        audio_ext: str,
        lyrics: list[LyricItem] | None = None,
        stems: tuple[bytes, bytes] | None = None,
    ) -> StoredSong:
        """Store the audio, lyrics, optional stems and finally the manifest (its presence means the song exists)."""
        s = self.settings
        audio_key = f"{song_id}{audio_ext}"
        await self.storage.put_bytes(s.source_bucket, audio_key, audio, content_type="application/octet-stream")
        if lyrics is not None:
            payload = lyrics_json(lyrics)
            await self.storage.put_bytes(s.lyrics_bucket, f"{song_id}.json", payload, content_type="application/json")
        if stems is not None:
            vocals, accompaniment = stems
            await self.storage.put_bytes(
                s.vocals_bucket, self.vocals_key(song_id, SUPPLIED_OPTION), vocals, content_type="audio/mpeg"
            )
            await self.storage.put_bytes(
                s.accompaniment_bucket,
                self.accompaniment_key(song_id, SUPPLIED_OPTION),
                accompaniment,
                content_type="audio/mpeg",
            )
        stored = StoredSong(
            song_id=song_id,
            audio_key=audio_key,
            has_lyrics=lyrics is not None,
            has_stems=stems is not None,
            active_option=SUPPLIED_OPTION if stems is not None else manifest.quality,
            created_at=time.time(),
            manifest=manifest,
        )
        await self.storage.put_bytes(
            s.source_bucket, self.manifest_key(song_id), stored.model_dump_json().encode(), content_type="application/json"
        )
        return stored

    @staticmethod
    def cover_key(song_id: str) -> str:
        return f"{song_id}.cover"

    async def put_cover(self, song_id: str, data: bytes) -> None:
        """Store the song's cover art (a PNG, JPEG or WebP image; ValueError for anything else)."""
        kind = image_type(data)
        if kind is None:
            raise NotAnImageError
        await self.storage.put_bytes(self.settings.source_bucket, self.cover_key(song_id), data, content_type=kind)

    async def get_cover(self, song_id: str) -> tuple[bytes, str] | None:
        """The song's cover art and its media type, or None when it has none."""
        key = self.cover_key(song_id)
        if not await self.storage.object_exists(self.settings.source_bucket, key):
            return None
        data = await self.storage.get_object(self.settings.source_bucket, key)
        kind = image_type(data)
        return None if kind is None else (data, kind)

    async def put_lyrics(self, song_id: str, lyrics: list[LyricItem]) -> None:
        """Store lyrics for a song that was ingested without any, and mark it as having them."""
        payload = lyrics_json(lyrics)
        await self.storage.put_bytes(self.settings.lyrics_bucket, f"{song_id}.json", payload, content_type="application/json")
        await self._mark_has_lyrics(song_id)

    async def _mark_has_lyrics(self, song_id: str) -> None:
        stored = await self.get_song(song_id)
        if stored is None:
            raise KeyError(song_id)
        marked = stored.model_copy(update={"has_lyrics": True})
        await self.storage.put_bytes(
            self.settings.source_bucket,
            self.manifest_key(song_id),
            marked.model_dump_json().encode(),
            content_type="application/json",
        )

    async def put_plain_lyrics(self, song_id: str, lines: list[str]) -> None:
        """Store untimed lyrics (one string per line) and mark the song as having lyrics."""
        payload = json.dumps(lines).encode()
        await self.storage.put_bytes(
            self.settings.lyrics_bucket, self.plain_key(song_id), payload, content_type="application/json"
        )
        await self._mark_has_lyrics(song_id)

    async def get_plain_lyrics(self, song_id: str) -> list[str]:
        """The untimed lyrics stored for the song, or none."""
        key = self.plain_key(song_id)
        if not await self.storage.object_exists(self.settings.lyrics_bucket, key):
            return []
        return [str(line) for line in json.loads(await self.storage.get_object(self.settings.lyrics_bucket, key))]

    async def delete_song(self, song_id: str) -> None:
        """Best-effort removal of everything stored for a song."""
        s = self.settings
        stored = await self.get_song(song_id)
        targets = [
            (s.source_bucket, self.manifest_key(song_id)),
            (s.source_bucket, self.cover_key(song_id)),
            (s.lyrics_bucket, f"{song_id}.json"),
            (s.lyrics_bucket, self.words_key(song_id)),
            (s.lyrics_bucket, self.plain_key(song_id)),
            (s.lyrics_bucket, self.edited_key(song_id)),
            *self._derived(song_id, keep_stems=False),
            *self._stems_of(song_id, (*option_names(), SUPPLIED_OPTION)),
        ]
        if stored:
            targets.append((s.source_bucket, stored.audio_key))
        await self._remove(targets)

    async def delete_derived(self, song_id: str, *, keep_stems: bool = False, option: str | None = None) -> None:
        """Remove what processing made (notes, recorded stage state, and the stems of ``option`` unless kept).

        The stems of the other options stay, so a song can be separated again with one more option. Stems from
        before options were kept are replaced by the new run, so they go too. The original stays.
        """
        await self._remove(self._derived(song_id, keep_stems=keep_stems, option=option))

    @staticmethod
    def kept_stem_names(option: str | None) -> list[str]:
        """The names of the stems ``option`` keeps as files of their own, in the registry's order (none for most)."""
        chosen = SEPARATION_OPTIONS.get(option) if option else None
        return [stem.lower() for stem in chosen.accompaniment_stems] if chosen and chosen.keep_stems else []

    async def kept_stems(self, song_id: str, option: str) -> list[str]:
        """The names of the stems ``option`` kept for the song that are stored (beside its accompaniment)."""
        bucket = self.settings.accompaniment_bucket
        return [
            name
            for name in self.kept_stem_names(option)
            if await self.storage.object_exists(bucket, stem_key(song_id, option, name))
        ]

    async def get_kept_stem(self, song_id: str, option: str, name: str) -> bytes:
        """The audio of one stem ``option`` kept for the song; KeyError when it did not keep one of that name."""
        if name not in await self.kept_stems(song_id, option):
            raise KeyError(name)
        return await self.storage.get_object(self.settings.accompaniment_bucket, stem_key(song_id, option, name))

    async def kept_stems_by_option(self, song_id: str) -> dict[str, list[str]]:
        """Each option the song has stems for that kept some apart -> the names of those stems."""
        kept = {option: await self.kept_stems(song_id, option) for option in await self.stem_options(song_id)}
        return {option: names for option, names in kept.items() if names}

    def _stems_of(self, song_id: str, options: tuple[str | None, ...]) -> list[tuple[str, str]]:
        s = self.settings
        return [
            target
            for option in options
            for target in (
                (s.vocals_bucket, self.vocals_key(song_id, option)),
                (s.accompaniment_bucket, self.accompaniment_key(song_id, option)),
                *((s.accompaniment_bucket, stem_key(song_id, option, name)) for name in self.kept_stem_names(option)),
            )
        ]

    def _derived(self, song_id: str, *, keep_stems: bool, option: str | None = None) -> list[tuple[str, str]]:
        s = self.settings
        targets = [
            (s.source_bucket, self.status_key(song_id)),
            (s.melody_bucket, f"{song_id}.json"),
            (s.melody_bucket, f"{song_id}.mid"),
            (s.lyrics_bucket, self.aligned_key(song_id)),  # made from the vocal stem, so reprocessing drops it
        ]
        if not keep_stems:
            targets += self._stems_of(song_id, (None, option) if option else (None,))
        return targets

    async def _delete_if_present(self, bucket: str, key: str) -> None:
        """Delete one object if it is there; unlike ``_remove``, an error is raised, not logged."""
        if await self.storage.object_exists(bucket, key):
            await self.storage.delete_object(bucket, key)

    async def _remove(self, targets: list[tuple[str, str]]) -> None:
        for bucket, key in targets:
            try:
                if await self.storage.object_exists(bucket, key):
                    await self.storage.delete_object(bucket, key)
            except (MinioException, urllib3.exceptions.HTTPError) as err:  # best effort: the rest are still removed
                logger.warning("could not remove an object from %s (%s)", bucket, type(err).__name__)

    # reads ----------------------------------------------------------------------------------------------------
    async def get_song(self, song_id: str) -> StoredSong | None:
        key = self.manifest_key(song_id)
        if not await self.storage.object_exists(self.settings.source_bucket, key):
            return None
        return StoredSong.model_validate_json(await self.storage.get_object(self.settings.source_bucket, key))

    async def list_songs(self) -> list[StoredSong]:
        try:
            names = await self.storage.list_objects(self.settings.source_bucket)
        except S3Error as err:
            if err.code == "NoSuchBucket":
                return []  # a fresh install: the bucket is made with the first song
            raise
        songs = []
        for name in names:
            if name and name.endswith(".manifest.json"):
                song = await self.get_song(name.removesuffix(".manifest.json"))
                if song:
                    songs.append(song)
        return sorted(songs, key=lambda song: song.created_at, reverse=True)

    async def get_lyrics(self, song_id: str) -> list[LyricItem]:
        """The song's lyrics as a list, whichever shape the stored document has; empty when there are none."""
        if not await self.storage.object_exists(self.settings.lyrics_bucket, f"{song_id}.json"):
            return []
        return normalize_lyrics(json.loads(await self.storage.get_object(self.settings.lyrics_bucket, f"{song_id}.json")))

    async def get_aligned_lyrics(self, song_id: str) -> AlignedLyrics | None:
        """The alignment stored beside the lyrics, or None. The original lyrics are never changed."""
        key = self.aligned_key(song_id)
        if not await self.storage.object_exists(self.settings.lyrics_bucket, key):
            return None
        return AlignedLyrics.model_validate_json(await self.storage.get_object(self.settings.lyrics_bucket, key))

    async def put_aligned_lyrics(self, song_id: str, aligned: AlignedLyrics) -> None:
        await self.storage.put_bytes(
            self.settings.lyrics_bucket,
            self.aligned_key(song_id),
            aligned.model_dump_json().encode(),
            content_type="application/json",
        )

    async def get_word_lyrics(self, song_id: str) -> WordTimedLyrics | None:
        """LRCLIB's word timing stored beside the lyrics, or None."""
        key = self.words_key(song_id)
        if not await self.storage.object_exists(self.settings.lyrics_bucket, key):
            return None
        return WordTimedLyrics.model_validate_json(await self.storage.get_object(self.settings.lyrics_bucket, key))

    async def put_word_lyrics(self, song_id: str, words: WordTimedLyrics) -> None:
        await self.storage.put_bytes(
            self.settings.lyrics_bucket,
            self.words_key(song_id),
            words.model_dump_json().encode(),
            content_type="application/json",
        )

    async def delete_word_lyrics(self, song_id: str) -> None:
        await self._delete_if_present(self.settings.lyrics_bucket, self.words_key(song_id))

    async def delete_aligned_lyrics(self, song_id: str) -> None:
        await self._delete_if_present(self.settings.lyrics_bucket, self.aligned_key(song_id))

    @staticmethod
    def edited_key(song_id: str) -> str:
        """Where a host's correction is kept, beside the original (notes in the melody bucket, lines in the lyrics one)."""
        return f"{song_id}.edited.json"

    async def put_melody(self, song_id: str, notes: list[dict[str, Any]]) -> None:
        """Store the song's notes as the notes service would have: for a song that came with them."""
        await self.storage.put_bytes(
            self.settings.melody_bucket, f"{song_id}.json", json.dumps(notes).encode(), content_type="application/json"
        )

    async def get_melody(self, song_id: str, *, edited: bool = True) -> list[dict[str, Any]] | None:
        """The song's notes: the corrected copy when there is one (unless ``edited`` is False), else as extracted."""
        if edited and (corrected := await self.get_edited_melody(song_id)) is not None:
            return corrected
        key = f"{song_id}.json"
        if not await self.storage.object_exists(self.settings.melody_bucket, key):
            return None
        notes: list[dict[str, Any]] = json.loads(await self.storage.get_object(self.settings.melody_bucket, key))
        return notes

    async def get_edited_melody(self, song_id: str) -> list[dict[str, Any]] | None:
        key = self.edited_key(song_id)
        if not await self.storage.object_exists(self.settings.melody_bucket, key):
            return None
        notes: list[dict[str, Any]] = json.loads(await self.storage.get_object(self.settings.melody_bucket, key))
        return notes

    async def put_edited_melody(self, song_id: str, notes: list[dict[str, Any]]) -> None:
        """Save corrected notes beside the extracted ones (which are kept, so the edit can be undone)."""
        data = json.dumps(notes).encode()
        await self.storage.put_bytes(
            self.settings.melody_bucket, self.edited_key(song_id), data, content_type="application/json"
        )

    async def delete_edited_melody(self, song_id: str) -> None:
        await self._delete_if_present(self.settings.melody_bucket, self.edited_key(song_id))

    async def get_edited_lyrics(self, song_id: str) -> list[LyricItem] | None:
        """The host's corrected lyric lines, or None when the song has none."""
        key = self.edited_key(song_id)
        if not await self.storage.object_exists(self.settings.lyrics_bucket, key):
            return None
        return normalize_lyrics(json.loads(await self.storage.get_object(self.settings.lyrics_bucket, key)))

    async def put_edited_lyrics(self, song_id: str, lines: list[LyricItem]) -> None:
        """Save corrected lyric lines beside the song's lyrics (which are kept, so the edit can be undone)."""
        await self.storage.put_bytes(
            self.settings.lyrics_bucket, self.edited_key(song_id), lyrics_json(lines), content_type="application/json"
        )

    async def delete_edited_lyrics(self, song_id: str) -> None:
        """Drop a host's corrected lines: the song's own lyrics are used again."""
        await self._delete_if_present(self.settings.lyrics_bucket, self.edited_key(song_id))

    async def _stem_option(self, song_id: str, option: str | None) -> str | None:
        """``option``, or the song's active one (None: the stems with the plain keys)."""
        if option is not None:
            return option
        stored = await self.get_song(song_id)
        return stored.active_option if stored else None

    async def set_active_option(self, song_id: str, option: str) -> None:
        """Make ``option``'s stems the ones that play (the caller checks that they exist)."""
        stored = await self.get_song(song_id)
        if stored is None:
            raise KeyError(song_id)
        await self.storage.put_bytes(
            self.settings.source_bucket,
            self.manifest_key(song_id),
            stored.model_copy(update={"active_option": option}).model_dump_json().encode(),
            content_type="application/json",
        )

    async def stem_options(self, song_id: str) -> list[str]:
        """The options with both stems stored, in the registry's order (uploaded stems last)."""
        return [
            option
            for option in (*option_names(), SUPPLIED_OPTION)
            if await self.has_vocals(song_id, option=option) and await self.has_accompaniment(song_id, option=option)
        ]

    async def _stem(self, song_id: str, part: str, option: str | None) -> tuple[str, str]:
        """The (bucket, key) of one stem of ``option``, or of the active option when None."""
        bucket = self.settings.vocals_bucket if part == "vocals" else self.settings.accompaniment_bucket
        return bucket, stem_key(song_id, await self._stem_option(song_id, option), part)

    async def has_vocals(self, song_id: str, option: str | None = None) -> bool:
        return await self.storage.object_exists(*await self._stem(song_id, "vocals", option))

    async def has_accompaniment(self, song_id: str, option: str | None = None) -> bool:
        return await self.storage.object_exists(*await self._stem(song_id, "accompaniment", option))

    async def get_vocals(self, song_id: str, option: str | None = None) -> bytes:
        return await self.storage.get_object(*await self._stem(song_id, "vocals", option))

    async def get_accompaniment(self, song_id: str, option: str | None = None) -> bytes:
        return await self.storage.get_object(*await self._stem(song_id, "accompaniment", option))

    async def get_lyrics_bytes(self, song_id: str) -> bytes:
        return lyrics_json(await self.get_lyrics(song_id))

    async def get_melody_bytes(self, song_id: str) -> bytes:
        return await self.storage.get_object(self.settings.melody_bucket, f"{song_id}.json")
