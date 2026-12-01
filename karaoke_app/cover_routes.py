"""``POST /api/v1/covers/backfill``: find cover art for the songs without any, as a background job (API key)."""

from fastapi import APIRouter

router = APIRouter()
LOOKUP_INTERVAL = 1.1  # seconds between online lookups: MusicBrainz asks for at most one request a second
