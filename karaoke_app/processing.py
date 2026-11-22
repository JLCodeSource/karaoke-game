"""
Queueing the processing that turns a stored original into stems and notes: at ingest, on request, and again after
a restart.

Every song records which processing versions it was queued with (``SongDoc.processing``), so songs made by an
older version can be found and processed again from their original. Redpanda keeps no messages across restarts, so
songs still queued or processing when the app starts are queued again.
"""

from dataclasses import dataclass

from catalog import CatalogStore
from publisher import Publisher
from settings import Settings
from shared.config import MELODY_VERSION, SEPARATION_VERSION
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.logger import logger
from store import SongStore

SUPPLIED = "supplied"  # the separation "version" of stems that came with the upload


def versions(quality: str, *, stems_supplied: bool) -> dict[str, str]:
    """What a song queued now will be made with."""
    separation = SUPPLIED if stems_supplied else f"{SEPARATION_VERSION}/{quality}"
    return {"separation": separation, "melody": MELODY_VERSION}


async def queue(
    publisher: Publisher, settings: Settings, song_id: str, audio_key: str, *, quality: str, stems_supplied: bool
) -> AudioProcessingCommandType:
    """Publish the command for a stored song: split it, or only extract notes when stems were supplied."""
    command_type = AudioProcessingCommandType.EXTRACT_MELODY if stems_supplied else AudioProcessingCommandType.SPLIT
    params: dict[str, str | float | int | bool] = {"source_key": audio_key, "quality": quality}
    command = AudioProcessingCommand(song_id=song_id, command=command_type, params=params, request_id=f"req-{song_id}")
    await publisher.publish(settings.audio_commands_topic, command, key=song_id)
    return command_type


class NotFoundError(LookupError):
    """No such song."""


@dataclass(frozen=True)
class Reprocessed:
    song_id: str
    command: AudioProcessingCommandType


async def reprocess(
    song_id: str,
    store: SongStore,
    publisher: Publisher,
    settings: Settings,
    catalog: CatalogStore | None,
    *,
    quality: str | None = None,
    melody_only: bool = False,
) -> Reprocessed:
    """
    Throw away what processing made and queue the song again from its original.

    ``melody_only`` keeps the stems and redoes the notes (always the case for songs whose stems were uploaded).
    ``quality`` picks the separation model; by default the one the song was uploaded with.
    """
    stored = await store.get_song(song_id)
    if stored is None:
        raise NotFoundError(song_id)
    keep_stems = melody_only or stored.has_stems
    chosen = quality or stored.manifest.quality
    await store.delete_derived(song_id, keep_stems=keep_stems)
    command = await queue(publisher, settings, song_id, stored.audio_key, quality=chosen, stems_supplied=keep_stems)
    if catalog is not None:
        current = versions(chosen, stems_supplied=keep_stems)
        if keep_stems and not stored.has_stems:  # stems kept from an earlier separation: that version still applies
            known = await catalog.get(song_id)
            if known is not None and "separation" in known.doc.processing:
                current["separation"] = known.doc.processing["separation"]
        await catalog.update_doc(song_id, processing=current)
        await catalog.set_status(song_id, "queued")
    logger.info("reprocessing %s (%s, quality %s)", song_id, command.value, chosen)
    return Reprocessed(song_id, command)


async def reprocess_outdated(
    store: SongStore, publisher: Publisher, settings: Settings, catalog: CatalogStore
) -> list[Reprocessed]:
    """Queue again every song whose separation or melody was made by an older version than the current one."""
    done = []
    for song in await catalog.all_songs():
        made = song.doc.processing
        separation_old = made.get("separation") not in (SUPPLIED, None) and not str(made["separation"]).startswith(
            f"{SEPARATION_VERSION}/"
        )
        melody_old = made.get("melody") != MELODY_VERSION
        if not (separation_old or melody_old):
            continue
        try:
            done.append(
                await reprocess(str(song.song_id), store, publisher, settings, catalog, melody_only=not separation_old)
            )
        except NotFoundError:
            logger.warning("catalog lists %s but its original is missing; skipped", song.song_id)
    return done


async def requeue_stuck(store: SongStore, publisher: Publisher, settings: Settings, catalog: CatalogStore) -> list[str]:
    """
    Queue again the songs that were waiting or being processed when the app last stopped.

    Their commands were lost with Redpanda's memory. Stems and notes that already exist are kept, so a song whose
    separation had finished only redoes its notes.
    """
    queued = []
    for song in await catalog.songs_with_status("queued", "processing"):
        song_id = str(song.song_id)
        stored = await store.get_song(song_id)
        if stored is None:
            continue
        stems = stored.has_stems or (await store.has_vocals(song_id) and await store.has_accompaniment(song_id))
        await queue(publisher, settings, song_id, stored.audio_key, quality=stored.manifest.quality, stems_supplied=stems)
        queued.append(song_id)
    if queued:
        logger.info("queued %d unfinished songs again: %s", len(queued), ", ".join(queued))
    return queued
