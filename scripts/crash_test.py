"""Kill the server in the middle of a batch and count what was lost.

    python scripts/crash_test.py

Starts its own server on port 8099, with its own crash log folder.
"""

import asyncio
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psycopg

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from app.config import settings  # noqa: E402
from simulator import Fleet  # noqa: E402

URL = "http://127.0.0.1:8099"


def start_server(folder):
    env = {**os.environ, "CRASH_LOG_DIR": folder}
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8099",
         "--log-level", "warning"], cwd=ROOT, env=env)
    for _ in range(100):
        try:
            if httpx.get(URL + "/health").status_code == 200:
                return server
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    server.kill()
    raise SystemExit("Server did not start")


def missing(confirmed):
    """How many confirmed readings are not in Postgres?"""
    ids, times = zip(*confirmed)
    with psycopg.connect(settings.database_url) as conn:
        found = conn.execute(
            """SELECT count(*) FROM unnest(%s::bigint[], %s::timestamptz[]) AS c(id, t)
               JOIN readings r ON r.drone_id = c.id AND r.recorded_at = c.t""",
            (list(ids), list(times))).fetchone()[0]
    return len(confirmed) - found


async def main():
    with tempfile.TemporaryDirectory() as folder:
        server = start_server(folder)
        fleet = Fleet(URL, "crash_test", "crash-test-123", 50, 10)
        fleet.set_up()
        flying = asyncio.create_task(fleet.run(report=False))
        await asyncio.sleep(13)  # batches run every 5 s, so this is mid-batch

        server.kill()  # no warning and no clean-up
        server.wait()
        await asyncio.sleep(0.5)
        fleet.running = False
        await flying
        print(f"Server killed. It had confirmed {len(fleet.saved):,} readings.")
        print(f"Missing from Postgres right after the crash: {missing(fleet.saved):,}")

        server = start_server(folder)
        lost = missing(fleet.saved)
        print(f"Missing after the restart: {lost:,}")
        server.terminate()
        server.wait()
    sys.exit(1 if lost else 0)


if __name__ == "__main__":
    asyncio.run(main())
