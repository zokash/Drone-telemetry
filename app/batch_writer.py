"""Moves readings from the crash log into Postgres, one transaction per file."""

import asyncio
import json
import logging
from pathlib import Path

import psycopg

from app.crash_log import CrashLog
from app.db import pool

log = logging.getLogger("uvicorn.error")

INSERT_READING = """
    INSERT INTO readings (drone_id, recorded_at, lat, lon, altitude_m, battery_pct)
    VALUES (%(drone_id)s, %(recorded_at)s, %(lat)s, %(lon)s,
            %(altitude_m)s, %(battery_pct)s)
    ON CONFLICT (drone_id, recorded_at) DO NOTHING
"""


def read_segment(path: Path) -> list[dict]:
    rows = []
    for line in path.read_bytes().splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            # A crash in the middle of a write leaves half a line. That reading
            # was never confirmed to the drone, so skipping it breaks no promise.
            log.warning("Skipped an unfinished line in %s", path.name)
    return rows


def load_segment(path: Path) -> int:
    """Insert a whole file in one transaction, then delete the file.

    The order matters. If we crash after the commit but before the delete, the
    file is loaded again on restart and ON CONFLICT skips the duplicates.
    Deleting first could lose readings.
    """
    rows = read_segment(path)
    if rows:
        with pool.connection() as conn:
            conn.cursor().executemany(INSERT_READING, rows)
    path.unlink()
    return len(rows)


async def store_segments(crash_log: CrashLog) -> None:
    """Close the current file, then load every finished file into Postgres."""
    for path in await crash_log.close_segment():
        try:
            count = await asyncio.to_thread(load_segment, path)
            log.info("Stored %d readings from %s", count, path.name)
        except psycopg.OperationalError as error:
            # Postgres is down. Keep the files and try again next time.
            log.warning("Postgres unavailable, keeping %s: %s", path.name, error)
            return
        except Exception:
            # This file can never load (for example, its drone doesn't exist).
            # Set it aside for a person to check, so it can't block the rest.
            log.exception("Could not load %s, renaming it to .bad", path.name)
            path.rename(path.with_suffix(".bad"))


async def run_batch_writer(crash_log: CrashLog, batch_seconds: float) -> None:
    while True:
        await asyncio.sleep(batch_seconds)
        try:
            await store_segments(crash_log)
        except Exception:
            log.exception("Batch failed, will try again")
