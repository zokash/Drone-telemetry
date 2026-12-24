"""What happens to the crash log when things go wrong."""

import asyncio
import json

import psycopg
import pytest

from app import batch_writer
from app.batch_writer import load_segment, store_segments
from app.config import settings
from app.crash_log import CrashLog


@pytest.fixture
def line(client, new_user):
    user = new_user("owner")
    drone_id = client.post("/drones", json={"name": "UAV-01"}, headers=user).json()["id"]
    return json.dumps({"drone_id": drone_id, "recorded_at": "2026-01-01T10:00:00Z",
                       "lat": 23.8, "lon": 70.2, "altitude_m": 400, "battery_pct": 90})


def stored():
    with psycopg.connect(settings.database_url) as conn:
        return conn.execute("SELECT count(*) FROM readings").fetchone()[0]


def test_files_left_by_a_crash_are_loaded(tmp_path, line):
    (tmp_path / "1.log").write_text(line + "\n")
    asyncio.run(store_segments(CrashLog(str(tmp_path), 0.05)))
    assert stored() == 1
    assert list(tmp_path.iterdir()) == []


def test_crash_between_commit_and_delete_makes_no_duplicates(tmp_path, line):
    for _ in range(2):  # the same file comes back, as if the delete never happened
        path = tmp_path / "1.log"
        path.write_text(line + "\n")
        load_segment(path)
    assert stored() == 1


def test_half_written_last_line_is_skipped(tmp_path, line):
    path = tmp_path / "1.log"
    path.write_text(line + "\n" + line[:40])
    assert load_segment(path) == 1


def test_files_are_kept_while_postgres_is_down(tmp_path, line, monkeypatch):
    path = tmp_path / "1.log"
    path.write_text(line + "\n")

    def down(_):
        raise psycopg.OperationalError("connection refused")

    with monkeypatch.context() as patch:
        patch.setattr(batch_writer, "load_segment", down)
        asyncio.run(store_segments(CrashLog(str(tmp_path), 0.05)))
    assert path.exists()

    asyncio.run(store_segments(CrashLog(str(tmp_path), 0.05)))
    assert stored() == 1 and not path.exists()


def test_a_file_that_can_never_load_is_set_aside(tmp_path, line):
    unknown_drone = json.dumps({**json.loads(line), "drone_id": 999_999_999})
    (tmp_path / "1.log").write_text(unknown_drone + "\n")
    (tmp_path / "2.log").write_text(line + "\n")
    asyncio.run(store_segments(CrashLog(str(tmp_path), 0.05)))
    assert [p.name for p in tmp_path.iterdir()] == ["1.bad"]
    assert stored() == 1


def test_waiting_drones_share_one_disk_write(tmp_path, monkeypatch):
    async def scenario():
        log = CrashLog(str(tmp_path), 0.05)
        writes = []
        real_write = log._write
        monkeypatch.setattr(log, "_write", lambda lines: (writes.append(len(lines)), real_write(lines)))
        drones = [asyncio.create_task(log.append(f"reading {n}")) for n in range(50)]
        await asyncio.sleep(0)
        assert not any(d.done() for d in drones)  # nothing confirmed before the write
        drones[0].cancel()                        # one drone leaving must not affect the rest
        await asyncio.sleep(0)
        await log.flush()
        await asyncio.gather(*drones[1:])
        await log.close_segment()
        return writes

    assert asyncio.run(scenario()) == [50]
