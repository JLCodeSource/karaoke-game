"""Responses several routes answer with."""

from fastapi import Response, status


def no_content() -> Response:
    """204: done, with nothing to say."""
    return Response(status_code=status.HTTP_204_NO_CONTENT)
