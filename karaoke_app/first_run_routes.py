"""``GET /api/v1/first-run``: what a fresh install still lacks, for the first-run guide (welcome.html).

Open to anyone, because the guide must show before there is a host to sign in as, and so it answers booleans only:
``host_exists``, ``music_mounted`` (the music root is a folder) and ``folders_chosen`` (a host added a music folder).
No name, path or count leaves here.
"""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from music_folders_routes import Library, Root
from players import Accounts

router = APIRouter()


class FirstRun(BaseModel):
    host_exists: bool
    music_mounted: bool
    folders_chosen: bool


def _accounts(request: Request) -> Accounts | None:
    accounts: Accounts | None = getattr(request.app.state, "accounts", None)
    return accounts


def _is_folder(root: Path | None) -> bool:
    """Mounted means the music root names a folder: a path in the settings that is not there is not a mount."""
    return root is not None and root.is_dir()


@router.get("/api/v1/first-run")
async def first_run(root: Root, library: Library, accounts: Annotated[Accounts | None, Depends(_accounts)]) -> FirstRun:
    """What the guide needs to know, and nothing else: three booleans."""
    return FirstRun(
        host_exists=accounts is not None and bool(await accounts.hosts()),
        music_mounted=_is_folder(root),
        folders_chosen=library is not None and bool(await library.folders()),
    )
