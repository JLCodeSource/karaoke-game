"""HTTP Range support for the audio routes, so <audio> can seek without downloading everything first."""

import re

from fastapi import Request, Response

_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


def ranged_response(request: Request, data: bytes, media_type: str) -> Response:
    size = len(data)
    headers = {"Accept-Ranges": "bytes"}
    header = request.headers.get("range")
    match = _RANGE.match(header.strip()) if header else None
    if not match or (not match.group(1) and not match.group(2)):
        return Response(content=data, media_type=media_type, headers=headers)
    if match.group(1):
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else size - 1
    else:  # suffix range: the last N bytes
        start = max(size - int(match.group(2)), 0)
        end = size - 1
    end = min(end, size - 1)
    if start >= size or start > end:
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return Response(content=data[start : end + 1], status_code=206, media_type=media_type, headers=headers)
