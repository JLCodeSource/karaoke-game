"""Running the find-missing job inside the app: one background task, picked up again after a restart."""

from fastapi import FastAPI

from find_missing import Perform


def lookups_for_app(app: FastAPI) -> Perform:
    """The lookups a run left by the last process uses."""
    del app
    raise NotImplementedError
