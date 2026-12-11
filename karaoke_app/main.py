import asyncio
import contextlib
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TypedDict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from admin_routes import router as admin_router
from admin_settings_routes import router as admin_settings_router
from api import router as api_router
from app_settings import AppSettings
from backfill import backfill
from body_limit import BodyLimitMiddleware
from catalog import Catalog
from cover_backfill import CoverSummary
from cover_routes import router as cover_router
from db import make_engine, make_sessions, upgrade
from deps import get_publisher, shutdown_publisher
from difficulty import rate_unrated
from error_handlers import register as register_error_handlers
from find_missing_job import FindMissingJob
from find_missing_routes import router as find_missing_router
from find_missing_store import RunStore
from first_run_routes import router as first_run_router
from host_audit import HostAudit, HostAuditPruner
from hosts_routes import router as hosts_router
from lyric_lines_routes import router as lyric_lines_router
from lyrics_fetch import BackfillSummary
from lyrics_jobs import BackfillJobs
from music_folders_routes import router as music_folders_router
from music_index import ScanCounts
from music_library import MusicLibrary
from music_routes import router as music_router
from name_routes import router as name_router
from passkeys_routes import router as passkeys_router
from performances import Performances
from performances_routes import router as performances_router
from phone_routes import router as phone_router
from pitch_traces_routes import router as pitch_traces_router
from players import Accounts
from players_routes import router as players_router
from processing import requeue_stuck
from queue_routes import router as queue_router
from ratings import Ratings
from ratings_routes import router as ratings_router
from recordings_routes import router as recordings_router
from security_headers import SecurityHeadersMiddleware
from settings import get_settings
from shared.utils.endpoints import DefaultEndpoints
from shared.utils.logger import logger, redact_uvicorn_logs
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient
from shares_routes import router as shares_router
from singing_queue import SingingQueue
from store import SongStore
from tracker import StatusTracker
from tv_desk import router as tv_desk_router
from ultrastar_routes import router as ultrastar_router


def _frontend_dir() -> Path | None:
    """The static player: FRONTEND_DIR, ./frontend (container) or ../frontend (checkout)."""
    here = Path(__file__).resolve().parent
    for candidate in (os.getenv("FRONTEND_DIR"), here / "frontend", here.parent / "frontend"):
        if candidate and Path(candidate).is_dir():
            return Path(candidate)
    return None


async def catch_up(catalog: Catalog) -> None:
    """Startup chores on the catalog. Each is skipped with a warning if storage or Redpanda is not reachable yet."""
    backfill_on = os.getenv("KARAOKE_DISABLE_BACKFILL") != "1"
    requeue_on = os.getenv("KARAOKE_DISABLE_REQUEUE") != "1"
    if not (backfill_on or requeue_on):
        return  # nothing needs storage (and MinioClient exits when MINIO_* is not set)
    store = SongStore(MinioClient(), get_settings())
    if backfill_on:
        try:  # songs stored before the catalog existed; quick when there is nothing to add
            await backfill(store, catalog)
        except Exception:  # a startup chore must not stop the app starting
            logger.exception("catalog backfill skipped")
        try:  # songs finished before difficulty ratings existed
            rated = await rate_unrated(store, catalog)
            if rated:
                logger.info("Rated the difficulty of %d songs", rated)
        except Exception:
            logger.exception("difficulty ratings skipped")
    if requeue_on:
        try:  # Redpanda forgot their commands when it restarted
            await requeue_stuck(store, get_publisher(), get_settings(), catalog)
        except Exception:
            logger.exception("could not queue unfinished songs again")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = None
    audit_pruner = None
    app.state.catalog = None
    app.state.backfill_jobs = BackfillJobs(BackfillSummary)
    app.state.cover_jobs = BackfillJobs(CoverSummary)
    app.state.music_jobs = BackfillJobs(ScanCounts)
    app.state.music_library = None
    app.state.find_missing = None
    app.state.queue = None
    app.state.accounts = None
    app.state.host_audit = None
    app.state.app_settings = None
    app.state.performances = None
    app.state.ratings = None
    url = get_settings().database_url
    if url:
        await asyncio.to_thread(upgrade, url)  # Alembic runs its own event loop, so off this one
        engine = make_engine(url)
        app.state.catalog = Catalog(make_sessions(engine))
        app.state.queue = SingingQueue(make_sessions(engine))
        app.state.accounts = Accounts(make_sessions(engine))
        app.state.host_audit = HostAudit(make_sessions(engine))
        app.state.app_settings = AppSettings(make_sessions(engine))
        audit_pruner = HostAuditPruner(
            app.state.host_audit,
            route_days=get_settings().host_audit_keep_days,
            grant_days=get_settings().host_audit_keep_grants_days,
        )
        audit_pruner.start()  # trims the host audit log now and then once a day (docs/security/hosts.md)
        app.state.performances = Performances(make_sessions(engine))
        app.state.ratings = Ratings(make_sessions(engine))
        app.state.music_library = MusicLibrary(make_sessions(engine))
        await app.state.music_library.reset_interrupted_scans()  # a scan the last run did not finish
        logger.info("Song catalog ready")
        await catch_up(app.state.catalog)
        app.state.find_missing = FindMissingJob(RunStore(make_sessions(engine)))
        await app.state.find_missing.resume_active(app)  # a run the last process left going
    else:
        logger.warning("DATABASE_URL is not set: running without the song catalog")
    tracker = None
    if os.getenv("KARAOKE_DISABLE_TRACKER") != "1":
        tracker = StatusTracker(
            SongStore(MinioClient(), get_settings()),
            RedpandaClient(group_id="karaoke-app-status"),
            catalog=app.state.catalog,
        )
        tracker.start()
        logger.info("Status tracker started")
    try:
        yield
    finally:
        await app.state.backfill_jobs.stop()
        await app.state.cover_jobs.stop()
        if audit_pruner:
            await audit_pruner.stop()
        await app.state.music_jobs.stop()
        if app.state.find_missing:
            await app.state.find_missing.stop()
        if tracker:
            await tracker.stop()
        await shutdown_publisher()
        if engine is not None:
            await engine.dispose()


DOCS_URLS = {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}
NO_DOCS_URLS = dict.fromkeys(DOCS_URLS)


def make_app(*, api_docs: bool) -> FastAPI:
    """The app. /docs, /redoc and /openapi.json are served only with ``api_docs`` (API_DOCS=1, for development)."""
    app = FastAPI(title="Karaoke API", lifespan=lifespan, **(DOCS_URLS if api_docs else NO_DOCS_URLS))
    app.add_middleware(BodyLimitMiddleware)  # inside CORS, so a 413 still carries the CORS headers
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )
    app.add_middleware(SecurityHeadersMiddleware)  # outermost, so a 413 or a CORS answer carries the policy too
    redact_uvicorn_logs()  # uvicorn logs every request URL, and the phone WebSocket's carries its token
    register_error_handlers(app)
    DefaultEndpoints(service_name="karaoke-app").register_endpoints(app)
    app.include_router(api_router)
    app.include_router(music_router)
    app.include_router(ultrastar_router)
    app.include_router(music_folders_router)
    app.include_router(name_router)
    app.include_router(find_missing_router)
    app.include_router(first_run_router)
    app.include_router(lyric_lines_router)
    app.include_router(cover_router)
    app.include_router(queue_router)
    app.include_router(ratings_router)
    app.include_router(players_router)
    app.include_router(hosts_router)
    app.include_router(admin_router)
    app.include_router(admin_settings_router)
    app.include_router(passkeys_router)
    app.include_router(performances_router)
    app.include_router(pitch_traces_router)
    app.include_router(recordings_router)
    app.include_router(shares_router)
    app.include_router(phone_router)
    app.include_router(tv_desk_router)
    frontend = _frontend_dir()
    if frontend is not None:
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


app = make_app(api_docs=get_settings().api_docs)  # tests read the schema with app.openapi(), not the URL


class UvicornOptions(TypedDict):
    host: str
    port: int
    proxy_headers: bool
    forwarded_allow_ips: str


def uvicorn_options() -> UvicornOptions:
    """How uvicorn serves the app: it believes X-Forwarded-For only from the proxies in TRUSTED_PROXIES, never from anyone."""
    proxies = get_settings().trusted_proxies
    if not proxies or "*" in proxies:
        message = "TRUSTED_PROXIES must list the proxy's address or network (not empty, not *)"
        raise ValueError(message)
    return {
        "host": os.getenv("HOST", "127.0.0.1"),  # image: 0.0.0.0
        "port": int(os.getenv("PORT", "5000")),
        "proxy_headers": True,
        "forwarded_allow_ips": ",".join(proxies),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", **uvicorn_options())
