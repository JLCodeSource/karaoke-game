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
from shared.schemas.song_package import StoredSong
from shared.separation_options import SEPARATION_OPTIONS, SUPPLIED_OPTION, stem_key
from shared.utils.logger import logger
from store import SongStore

SUPPLIED = "supplied"  # the "version" of stems, or of notes, that came with the upload


def separating_option(stored: StoredSong) -> str:
    """The option to separate a song with: its active one, unless that is the upload's stems (then the manifest's)."""
    active = stored.active_option
    return active if active in SEPARATION_OPTIONS else stored.manifest.quality


def versions(quality: str, *, stems_supplied: bool, melody_supplied: bool = False) -> dict[str, str]:
    """What a song queued now will be made with."""
    separation = SUPPLIED if stems_supplied else f"{SEPARATION_VERSION}/{quality}"
    return {"separation": separation, "melody": SUPPLIED if melody_supplied else MELODY_VERSION}


async def queue(
    publisher: Publisher,
    settings: Settings,
    song_id: str,
    audio_key: str,
    *,
    quality: str,
    stems_supplied: bool,
    active_option: str | None = None,
    later: bool = False,
    skip_melody: bool = False,
) -> AudioProcessingCommandType:
    """Publish the command for a stored song: split it, or only extract notes from the stems it has.

    ``skip_melody`` is for a song that came with its notes: the split then makes no notes after the stems.

    The notes are made from the vocals of ``active_option`` (a name of the registry or "supplied"), whichever
    separation produced them. ``later`` marks a split of one of the song's other options, run when time allows.
    """
    command_type = AudioProcessingCommandType.EXTRACT_MELODY if stems_supplied else AudioProcessingCommandType.SPLIT
    params: dict[str, str | float | int | bool] = {"source_key": audio_key, "quality": quality}
    if later:
        params["later"] = True
    if skip_melody:
        params["skip_melody"] = True
    if stems_supplied:
        params["audio_path"] = f"minio://{settings.vocals_bucket}/{stem_key(song_id, active_option, 'vocals')}"
    command = AudioProcessingCommand(song_id=song_id, command=command_type, params=params, request_id=f"req-{song_id}")
    await publisher.publish(settings.audio_commands_topic, command, key=song_id)
    return command_type


class NotFoundError(LookupError):
    """No such song."""


class NoStemsError(LookupError):
    """The song has no stems for that option."""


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

    ``melody_only`` keeps the stems and redoes the notes (also the default for songs whose stems were uploaded).
    ``quality`` picks the separation option: its stems are made again and become the active ones, and the stems
    of the other options stay. By default it is the option the song was uploaded with.
    """
    stored = await store.get_song(song_id)
    if stored is None:
        raise NotFoundError(song_id)
    keep_stems = melody_only or (stored.has_stems and quality is None)  # uploaded stems stay unless an option is asked for
    chosen = quality or stored.manifest.quality
    active = stored.active_option
    await store.delete_derived(song_id, keep_stems=keep_stems, option=None if keep_stems else chosen)
    if not keep_stems:  # the stems of the other options stay; this run's become the active ones
        await store.set_active_option(song_id, chosen)
        active = chosen
    command = await queue(
        publisher, settings, song_id, stored.audio_key, quality=chosen, stems_supplied=keep_stems, active_option=active
    )
    if catalog is not None:
        current = versions(chosen, stems_supplied=keep_stems)
        if keep_stems and active in SEPARATION_OPTIONS:
            current["separation"] = f"{SEPARATION_VERSION}/{active}"
        elif keep_stems and active != SUPPLIED_OPTION:  # stems from before options: that version still applies
            known = await catalog.get(song_id)
            if known is not None and "separation" in known.doc.processing:
                current["separation"] = known.doc.processing["separation"]
        await catalog.update_doc(song_id, processing=current)
        await catalog.set_status(song_id, "queued")
    logger.info("reprocessing %s (%s, quality %s)", song_id, command.value, chosen)
    return Reprocessed(song_id, command)


async def activate(
    song_id: str, option: str, store: SongStore, publisher: Publisher, settings: Settings, catalog: CatalogStore | None
) -> Reprocessed:
    """Make ``option``'s stems the ones that play, and make the notes again from its vocals."""
    stored = await store.get_song(song_id)
    if stored is None:
        raise NotFoundError(song_id)
    if option not in await store.stem_options(song_id):
        raise NoStemsError(option)
    await store.set_active_option(song_id, option)
    return await reprocess(song_id, store, publisher, settings, catalog, melody_only=True)


def _outdated(made: dict[str, str]) -> tuple[bool, bool]:
    """Whether a song's separation, and its notes, were made by an older version than the current one."""
    separation_old = made.get("separation") not in (SUPPLIED, None) and not str(made["separation"]).startswith(
        f"{SEPARATION_VERSION}/"
    )
    return separation_old, made.get("melody") not in (SUPPLIED, MELODY_VERSION)


async def reprocess_outdated(
    store: SongStore, publisher: Publisher, settings: Settings, catalog: CatalogStore
) -> list[Reprocessed]:
    """Queue again every song whose separation or melody was made by an older version than the current one."""
    done = []
    for song in await catalog.all_songs():
        separation_old, melody_old = _outdated(song.doc.processing)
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
        stems = await store.has_vocals(song_id) and await store.has_accompaniment(song_id)  # the active option's
        active = stored.active_option
        await queue(
            publisher,
            settings,
            song_id,
            stored.audio_key,
            quality=separating_option(stored),
            stems_supplied=stems,
            active_option=active,
        )
        queued.append(song_id)
    if queued:
        logger.info("queued %d unfinished songs again: %s", len(queued), ", ".join(queued))
    return queued
