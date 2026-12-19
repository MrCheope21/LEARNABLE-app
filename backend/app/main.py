import asyncio
import gc
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from sqlalchemy.orm import Session, sessionmaker

from app.api.documents import get_max_upload_bytes
from app.api.errors import register_exception_handlers
from app.api.headers import SecurityHeadersMiddleware
from app.api.limits import MULTIPART_OVERHEAD_BYTES, BodySizeLimitMiddleware
from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_session_factory
from app.services import push
from app.services.recovery import recover_stale_jobs
from app.web import install_web_app

logger = logging.getLogger(__name__)


def sweep_interrupted_jobs(session_factory: sessionmaker[Session]) -> None:
    """One recovery pass. Never raises: recovery must not stop the server or its loop."""
    try:
        with session_factory() as db:
            recover_stale_jobs(db)
    except Exception:
        logger.exception("Recovery of interrupted jobs failed")


async def _recovery_loop(interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        await asyncio.to_thread(sweep_interrupted_jobs, _session_factory())


async def _reminder_loop(interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        await asyncio.to_thread(push.reminder_job, _session_factory(), push.get_push_sender)


def _session_factory() -> sessionmaker[Session]:
    factory: sessionmaker[Session] = app.dependency_overrides.get(
        get_session_factory, get_session_factory
    )()
    return factory


def _tune_garbage_collector() -> None:
    """A page of a large course builds tens of thousands of objects that all live until the
    response is sent: with Python's defaults, up to a third of the request went into scanning
    them, and the app's own modules, again and again. What is loaded at startup is set aside
    for good, and collections run less often (they still run)."""
    gc.collect()
    gc.freeze()
    gc.set_threshold(50_000, 20, 20)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Validate configuration at startup so a missing/weak AUTH_SECRET stops the server
    # immediately, instead of surfacing as a 500 on the first authenticated request.
    settings = get_settings()
    configure_logging(settings.log_level)
    _tune_garbage_collector()
    interval = settings.job_recovery_interval_seconds
    loops: list[asyncio.Task[None]] = []
    if interval:
        # Jobs run in-process: any left PROCESSING/GENERATING by a previous process are lost.
        await asyncio.to_thread(sweep_interrupted_jobs, _session_factory())
        loops.append(asyncio.create_task(_recovery_loop(interval)))
    if settings.push_reminder_interval_seconds and push.get_push_sender() is not None:
        loops.append(asyncio.create_task(_reminder_loop(settings.push_reminder_interval_seconds)))
    try:
        yield
    finally:
        for loop in loops:
            loop.cancel()
            with suppress(asyncio.CancelledError):
                await loop


app = FastAPI(title="Adaptive AI Learning Platform API", lifespan=lifespan)
register_exception_handlers(app)
app.add_middleware(
    BodySizeLimitMiddleware,
    limit_bytes=lambda: get_max_upload_bytes() + MULTIPART_OVERHEAD_BYTES,
)
# Added last, so it runs first and also covers error responses from the other middleware.
app.add_middleware(SecurityHeadersMiddleware)
app.include_router(api_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# Last: only paths no route matched reach it (and only when WEB_DIST_DIR is set).
install_web_app(app)
