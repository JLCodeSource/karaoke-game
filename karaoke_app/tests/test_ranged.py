from fastapi import Request

from ranged import ranged_response

DATA = b"0123456789"


def request_with(range_header: str | None) -> Request:
    headers = [(b"range", range_header.encode())] if range_header else []
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers})


def test_no_range_returns_everything() -> None:
    response = ranged_response(request_with(None), DATA, "audio/mpeg")
    assert (response.status_code, response.body, response.headers["accept-ranges"]) == (200, DATA, "bytes")


def test_closed_open_ended_and_suffix_ranges() -> None:
    assert ranged_response(request_with("bytes=2-4"), DATA, "audio/mpeg").body == b"234"
    assert ranged_response(request_with("bytes=7-"), DATA, "audio/mpeg").body == b"789"
    assert ranged_response(request_with("bytes=-3"), DATA, "audio/mpeg").body == b"789"
    assert ranged_response(request_with("bytes=8-100"), DATA, "audio/mpeg").body == b"89"


def test_content_range_header() -> None:
    response = ranged_response(request_with("bytes=2-4"), DATA, "audio/mpeg")
    assert (response.status_code, response.headers["content-range"]) == (206, "bytes 2-4/10")


def test_unsatisfiable_and_malformed_ranges() -> None:
    unsatisfiable = ranged_response(request_with("bytes=20-30"), DATA, "audio/mpeg")
    assert (unsatisfiable.status_code, unsatisfiable.headers["content-range"]) == (416, "bytes */10")
    assert ranged_response(request_with("bytes=5-2"), DATA, "audio/mpeg").status_code == 416
    assert ranged_response(request_with("garbage"), DATA, "audio/mpeg").body == DATA
    assert ranged_response(request_with("bytes=-"), DATA, "audio/mpeg").body == DATA
