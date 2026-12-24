"""Puts the app together: startup, shutdown and routes."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

from app import auth, drones, sockets
from app.batch_writer import run_batch_writer, store_segments
from app.config import settings
from app.crash_log import CrashLog
from app.db import create_tables, pool
from app.live import LivePositions


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- startup ---
    pool.open()
    create_tables()
    crash_log = CrashLog(settings.crash_log_dir, settings.flush_seconds)
    app.state.crash_log = crash_log
    app.state.live = LivePositions(settings.lost_after_seconds)

    # Recovery: files still here were left by a crash. Load them first.
    await store_segments(crash_log)

    tasks = [
        asyncio.create_task(crash_log.run_flusher()),
        asyncio.create_task(run_batch_writer(crash_log, settings.batch_seconds)),
    ]
    yield
    # --- shutdown: stop the loops, then store whatever is left ---
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await crash_log.flush()
    await store_segments(crash_log)
    pool.close()


app = FastAPI(title="Drone Telemetry", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(drones.router)
app.include_router(sockets.router)


@app.exception_handler(psycopg.OperationalError)
async def database_down(request, error):
    return JSONResponse({"detail": "Database unavailable, try again soon"}, 503)


@app.get("/health", tags=["system"])
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).parent / "static" / "index.html")
