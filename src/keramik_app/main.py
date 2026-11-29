"""FastAPI application."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import integration
from .api import router
from .config import get_settings
from .db import init_db
from .scale import ScaleService

STATIC_DIR = Path(__file__).parent / "static"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def _sync_loop() -> None:
    while True:
        await integration.sync_pending()
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    app.state.scale = ScaleService(settings)
    app.state.scale.start()
    sync_task = asyncio.create_task(_sync_loop())
    yield
    sync_task.cancel()
    with suppress(asyncio.CancelledError):
        await sync_task
    await app.state.scale.stop()


app = FastAPI(title="Keramik App", lifespan=lifespan)
app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def no_cache(request: Request, call_next):
    # iOS home-screen apps cache aggressively; force revalidation (ETag) on every load.
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/manifest.json", include_in_schema=False)
def manifest():
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")
