"""Running the find-missing job inside the app: one background task, picked up again after a restart."""

from find_missing import Perform


def lookups_for_app() -> Perform:
    """The lookups a run left by the last process uses."""
    raise NotImplementedError
