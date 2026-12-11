"""Answers several routes give."""

from fastapi import HTTPException, Response, status


def no_content() -> Response:
    """204: done, with nothing to say."""
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def lookups_off() -> HTTPException:
    """503: ENRICH_ONLINE=0, so nothing is looked up online."""
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Online lookups are switched off (ENRICH_ONLINE=0)")
