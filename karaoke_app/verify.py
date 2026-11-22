"""
Check stored files against the SHA-256 the catalog recorded for them.

Every file of every song is read back and hashed; anything missing or different is reported. Run it with
``docker compose exec karaoke-app uv run python verify.py``: the exit status is 1 when something is wrong.
"""

import asyncio
import hashlib
import sys
from dataclasses import dataclass, field

from catalog import Catalog, CatalogStore
from store import SongStore


@dataclass
class VerifyReport:
    checked: int = 0
    missing: list[str] = field(default_factory=list)  # "song_id role key"
    changed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing and not self.changed


def _bucket(store: SongStore, role: str) -> str:
    s = store.settings
    return {"vocals": s.vocals_bucket, "accompaniment": s.accompaniment_bucket}.get(role, s.source_bucket)


async def verify(store: SongStore, catalog: CatalogStore) -> VerifyReport:
    """Hash every recorded file and compare it with the catalog."""
    report = VerifyReport()
    for song in await catalog.all_songs():
        for role, recorded in song.doc.files.items():
            label = f"{song.song_id} {role} {recorded.key}"
            report.checked += 1
            bucket = _bucket(store, role)
            if not await store.storage.object_exists(bucket, recorded.key):
                report.missing.append(label)
                continue
            data = await store.storage.get_object(bucket, recorded.key)
            if hashlib.sha256(data).hexdigest() != recorded.sha256:
                report.changed.append(label)
    return report


def _main() -> int:  # pragma: no cover - manual use
    from db import make_engine, make_sessions
    from settings import get_settings
    from shared.utils.minio import MinioClient

    url = get_settings().database_url
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2

    async def run() -> VerifyReport:
        engine = make_engine(url)
        try:
            return await verify(SongStore(MinioClient(), get_settings()), Catalog(make_sessions(engine)))
        finally:
            await engine.dispose()

    report = asyncio.run(run())
    for line in report.missing:
        print(f"missing: {line}")
    for line in report.changed:
        print(f"changed: {line}")
    print(f"checked {report.checked} files: {len(report.missing)} missing, {len(report.changed)} changed")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(_main())
